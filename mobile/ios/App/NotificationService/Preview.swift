import CryptoKit
import Foundation
import ImageIO

/// Public assets only. Never forward the device's cookies, credentials or redirects.
final class Preview: NSObject, URLSessionTaskDelegate {
    private static let limit = 1_048_576
    static let budget: TimeInterval = 3

    static func url(_ raw: String) -> URL? {
        guard raw.utf8.count <= 256,
              raw.range(of: #"\Ahttps://linnex\.io/static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:png|jpg|jpeg)\z"#,
                        options: .regularExpression) != nil else { return nil }
        return URL(string: raw)
    }

    // Only one public preview per extension. Never persist headers, cookies, or notification data.
    private struct Entry: Codable {
        let url: URL
        let saved: Date
        let data: Data
        let checksum: Data

        init(url: URL, data: Data) {
            self.url = url
            self.saved = Date()
            self.data = data
            self.checksum = Data(SHA256.hash(data: data))
        }
    }

    static func cached(_ url: URL, at cache: URL) -> Data? {
        guard Self.url(url.absoluteString) != nil,
              let bytes = try? Data(contentsOf: cache, options: .mappedIfSafe),
              bytes.count <= limit + 4096, let entry = try? PropertyListDecoder().decode(Entry.self, from: bytes),
              entry.url == url, (0..<300).contains(Date().timeIntervalSince(entry.saved)),
              SHA256.hash(data: entry.data).elementsEqual(entry.checksum),
              valid(entry.data, for: url) else { return nil }
        return entry.data
    }

    static func validatedOriginal(_ data: Data, for url: URL, cache: URL?) -> Data? {
        guard Self.url(url.absoluteString) != nil, valid(data, for: url) else { return nil }
        if let cache, !Task.isCancelled,
           let entry = try? PropertyListEncoder().encode(Entry(url: url, data: data)) {
            try? entry.write(to: cache, options: .atomic)
        }
        return data
    }

    static func load(_ url: URL, configuration: URLSessionConfiguration = .ephemeral,
                     cache: URL? = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)
                        .first?.appendingPathComponent("push-preview.plist")) async throws -> Data? {
        guard Self.url(url.absoluteString) != nil else { return nil }
        if let cache, let data = cached(url, at: cache) { return data }
        configuration.timeoutIntervalForResource = budget
        configuration.timeoutIntervalForRequest = budget
        configuration.httpAdditionalHeaders = ["Accept-Encoding": "identity"]
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        let session = URLSession(configuration: configuration, delegate: Preview(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (bytes, response) = try await session.bytes(from: url)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              response.mimeType == (url.pathExtension == "png" ? "image/png" : "image/jpeg"),
              response.expectedContentLength <= limit else { return nil }
        var data = Data()
        for try await byte in bytes {
            guard data.count < limit, !Task.isCancelled else { return nil }
            data.append(byte)
        }
        guard response.expectedContentLength < 0 || data.count == response.expectedContentLength else { return nil }
        // Use short heuristic freshness only for static resources with no explicit cache policy.
        let cacheable = ["", "accept-encoding"].contains(http.value(forHTTPHeaderField: "Vary")?.lowercased() ?? "")
            && ["Cache-Control", "Expires", "Pragma", "Set-Cookie", "Age"].allSatisfy {
                http.value(forHTTPHeaderField: $0) == nil
            }
        return validatedOriginal(data, for: url, cache: cacheable ? cache : nil)
    }

    struct Attachment {
        let bytes: Data
        let ext: String
    }

    // Only a validated original may enter the URL cache.
    static func attachment(for url: URL, original: Data?, preview: String?) -> Attachment? {
        guard Self.url(url.absoluteString) != nil else { return nil }
        if let original { return Attachment(bytes: original, ext: url.pathExtension) }
        guard let preview, !preview.isEmpty, preview.utf8.count <= 2048,
              let data = Data(base64Encoded: preview), data.base64EncodedString() == preview,
              valid(data, for: url.appendingPathExtension("jpg"), maxDimension: 96) else { return nil }
        return Attachment(bytes: data, ext: "jpg")
    }

    static func valid(_ data: Data, for url: URL, maxDimension: Int = 2048) -> Bool {
        // With no Content-Length, a truncated transfer can report success and expose valid dimensions.
        let trailer: [UInt8] = url.pathExtension == "png"
            ? [0, 0, 0, 0, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82] // IEND
            : [0xff, 0xd9] // EOI
        guard data.count <= limit, data.suffix(trailer.count).elementsEqual(trailer),
              let source = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetStatus(source) == .statusComplete, CGImageSourceGetCount(source) == 1,
              let type = CGImageSourceGetType(source) as String?, type == (url.pathExtension == "png" ? "public.png" : "public.jpeg"),
              let meta = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = meta[kCGImagePropertyPixelWidth] as? Int, (1...maxDimension).contains(width),
              let height = meta[kCGImagePropertyPixelHeight] as? Int, (1...maxDimension).contains(height)
        else { return false }
        return true
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
