import Foundation
import Network
import ImageIO

@main
struct CheckPreview {
    static func main() async {
        do { try await check() }
        catch {
            print("Preview failed", error.localizedDescription)
            exit(1)
        }
    }

    static func check() async throws {
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "jpeg" {
            let file = URL(fileURLWithPath: CommandLine.arguments[2])
            let bytes = try Data(contentsOf: file)
            guard Preview.valid(bytes, for: file),
                  !Preview.valid(bytes.dropLast(), for: file),
                  !Preview.valid(bytes.prefix(12 * 1024), for: file),
                  !Preview.valid(bytes, for: file.appendingPathExtension("png")),
                  let source = CGImageSourceCreateWithData(bytes as CFData, nil),
                  let decoded = CGImageSourceCreateImageAtIndex(source, 0, nil),
                  decoded.width == 2048, decoded.height == 2048
            else { throw CocoaError(.fileReadCorruptFile) }
            print("JPEG 2048x2048", bytes.count, "bytes, rejected both cuts and wrong type")
            return
        }
        let url = Preview.url("https://linnex.io/static/core/pwa/icons/icon-192x192.png")!
        if CommandLine.arguments.count == 4, CommandLine.arguments[1] == "disk" {
            let png = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[2]))
            let cache = URL(fileURLWithPath: CommandLine.arguments[3])
            let other = url.deletingLastPathComponent().appendingPathComponent("other.png")
            guard Preview.cached(url, at: cache) == nil,
                  Preview.validatedOriginal(png, for: url, cache: cache) == png,
                  Preview.cached(url, at: cache) == png,
                  Preview.cached(other, at: cache) == nil,
                  Preview.validatedOriginal(png.dropLast(), for: url, cache: cache) == nil,
                  Preview.cached(url, at: cache) == png
            else { throw CocoaError(.fileReadCorruptFile) }
            print("disk", png.count, "bytes, exact URL, truncated replacement rejected")
            return
        }
        guard CommandLine.arguments.count == 5, let port = UInt16(CommandLine.arguments[1]),
              let endpoint = NWEndpoint.Port(rawValue: port) else { fatalError("Expected relay port and case") }
        let mode = CommandLine.arguments[2]
        let config = URLSessionConfiguration.ephemeral
        config.proxyConfigurations = [ProxyConfiguration(httpCONNECTProxy: .hostPort(host: "127.0.0.1", port: endpoint))]
        precondition(Preview.url("https://linnex.io/static/../private.png") == nil)
        precondition(Preview.url(url.absoluteString + "?secret=1") == nil)
        let cache = URL(fileURLWithPath: CommandLine.arguments[3])
        let preview = CommandLine.arguments[4]
        for invalid in [nil, "", "!", String(preview.dropLast(4)), preview + preview] {
            precondition(Preview.attachment(for: url, original: nil, preview: invalid) == nil)
        }
        var original: Data?
        let start = ContinuousClock.now
        do {
            let data = try await Preview.load(url, configuration: config, cache: cache)
            original = data
            if mode == "interrupt" {
                if let data { print("Unexpected bytes", data.count); throw CocoaError(.fileReadCorruptFile) }
            } else {
                guard mode != "slow", let data, let source = CGImageSourceCreateWithData(data as CFData, nil),
                      let image = CGImageSourceCreateImageAtIndex(source, 0, nil), image.width == 192, image.height == 192
                else { throw CocoaError(.fileReadCorruptFile) }
            }
        } catch let error as URLError {
            guard (mode == "slow" && error.code == .timedOut)
                || (mode == "interrupt" && error.code == .networkConnectionLost) else { throw error }
        }
        let elapsed = start.duration(to: .now)
        guard elapsed < .seconds(Preview.budget + 1) else { print("Budget exceeded", elapsed); exit(1) }
        if mode == "slow" { precondition(elapsed > .seconds(Preview.budget - 0.5)) }
        if mode == "cached" { precondition(elapsed < .seconds(1)) }
        let fallback = mode == "slow" || mode == "interrupt"
        let size = fallback ? 96 : 192
        guard let selected = Preview.attachment(for: url, original: original, preview: preview),
              selected.ext == (fallback ? "jpg" : "png"),
              selected.bytes == (fallback ? Data(base64Encoded: preview) : original),
              let source = CGImageSourceCreateWithData(selected.bytes as CFData, nil),
              let decoded = CGImageSourceCreateImageAtIndex(source, 0, nil),
              decoded.width == size, decoded.height == size else { throw CocoaError(.fileReadCorruptFile) }
        print(mode, elapsed, selected.ext, size)
    }
}
