using System;
using System.IO;
using System.Text.Json;

using var request = JsonDocument.Parse(Console.OpenStandardInput());
var input = request.RootElement;
string version = input.GetProperty("args").GetProperty("version").GetString()!;
bool writable;
try
{
    using var output = File.Open("program.dll", FileMode.Open, FileAccess.Write);
    writable = true;
}
catch (Exception error) when (error is UnauthorizedAccessException or IOException)
{
    writable = false;
}
Console.WriteLine(JsonSerializer.Serialize(new {
    ok = version.Split('.')[0] == "2",
    state = input.GetProperty("state"),
    boot = File.ReadAllText("/proc/sys/kernel/random/boot_id").Trim(),
    routes = File.ReadAllLines("/proc/net/route").Length - 1,
    source = File.Exists("Main.cs"),
    writable
}));
