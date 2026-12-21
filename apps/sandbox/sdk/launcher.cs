using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

static class Launcher
{
    // Prepare both wire directions without loading the user assembly.
    static void PrepareProtocol()
    {
        var frame = new Dictionary<string, object?>
        {
            ["status"] = "completed",
            ["state"] = new Dictionary<string, object?>(),
            ["state_returned"] = false,
            ["result"] = 0L,
        };
        using var sample = JsonDocument.Parse(JsonSerializer.Serialize(frame));
        foreach (var item in sample.RootElement.EnumerateObject())
        {
            if (item.Value.ValueKind == JsonValueKind.Number) item.Value.TryGetInt64(out _);
        }
        _ = sample.RootElement.GetProperty("status").GetString();
        _ = Console.In;
        _ = Console.Error;
    }

    static void Main()
    {
        var image = File.ReadAllBytes("program.dll");
        PrepareProtocol();
        using var signal = new FileStream(new SafeFileHandle(
            (IntPtr)int.Parse(Environment.GetEnvironmentVariable("LINNEX_CALL_FD")!), false), FileAccess.Write);
        signal.Write("ready\n"u8);
        signal.Flush();
        if (Console.In.Peek() < 0) return;
        var entry = Assembly.Load(image).EntryPoint ?? throw new MissingMethodException();
        if (entry.Invoke(null, null) is Task task) task.GetAwaiter().GetResult();
    }
}
