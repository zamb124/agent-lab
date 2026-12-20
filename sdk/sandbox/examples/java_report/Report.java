import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.io.BufferedReader;
import java.io.FileReader;
import java.io.FileWriter;
import java.util.Map;

import static java.nio.charset.StandardCharsets.UTF_8;

public class Report {
    public static void main(String[] args) throws Exception {
        Gson json = new Gson();
        String text = args[0];
        var request = Map.of("name", "tools.wiki_parse_markdown", "kwargs", Map.of("markdown", text));
        try (var calls = new FileWriter("/proc/self/fd/3", UTF_8);
             var replies = new BufferedReader(new FileReader("/proc/self/fd/4", UTF_8))) {
            calls.write(json.toJson(request) + "\n");
            calls.flush();
            var reply = json.fromJson(replies.readLine(), JsonObject.class);
            if (!"ok".equals(reply.get("status").getAsString())) {
                throw new IllegalStateException("Wiki check failed");
            }
            int count = reply.getAsJsonObject("result").get("notice_count").getAsInt();
            String report = "Characters: " + text.codePointCount(0, text.length()) + "\nWiki notices: " + count;
            System.out.println(json.toJson(Map.of("text", report)));
        }
    }
}
