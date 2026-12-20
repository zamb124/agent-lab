using System;
using System.IO;
using System.Reflection;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;

var plugin = Assembly.LoadFrom("Humanizer.dll");
var method = plugin.GetType("Humanizer.InflectorExtensions", true)!
    .GetMethod("Pluralize", new[] { typeof(string), typeof(bool) })!;
var pluralize = method.CreateDelegate<Func<string, bool, string>>();
var text = pluralize(args[0], true);

using var calls = new StreamWriter(new FileStream(new SafeFileHandle((IntPtr)3, false), FileAccess.Write));
using var replies = new StreamReader(new FileStream(new SafeFileHandle((IntPtr)4, false), FileAccess.Read));
calls.WriteLine(JsonSerializer.Serialize(new {
    name = "tools.wiki_parse_markdown", kwargs = new { markdown = text }
}));
calls.Flush();
using var reply = JsonDocument.Parse(replies.ReadLine()!);
var root = reply.RootElement;
if (root.GetProperty("status").GetString() != "ok") throw new Exception("Wiki check failed");
int count = root.GetProperty("result").GetProperty("notice_count").GetInt32();
Console.WriteLine(JsonSerializer.Serialize(new { text = $"{text}\nWiki notices: {count}" }));
