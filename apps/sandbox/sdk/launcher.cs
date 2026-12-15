using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

static class Launcher
{
    static async Task Main()
    {
        var image = File.ReadAllBytes("program.dll");
        // Initialize the SDK wire format before advertising a ready process.
        var envelope = new Dictionary<string, object?> { ["state"] = new Dictionary<string, object?>() };
        using (JsonDocument.Parse(JsonSerializer.SerializeToUtf8Bytes(envelope))) { }
        using var signal = new FileStream(new SafeFileHandle(
            (IntPtr)int.Parse(Environment.GetEnvironmentVariable("LINNEX_CALL_FD")!), false), FileAccess.Write);
        signal.Write("ready\n"u8);
        signal.Flush();
        if (Console.In.Peek() < 0) return;
        var entry = Assembly.Load(image).EntryPoint ?? throw new MissingMethodException();
        if (entry.Invoke(null, null) is Task task) await task;
    }
}
