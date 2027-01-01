using System;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using System.Collections.Generic;
using Microsoft.Win32.SafeHandles;

FLOW_INTERRUPT_DECLARATION
public sealed partial class UserCode
{
    public static Dictionary<string, object?> variables { get; private set; } = new();

    static FileStream Pipe(string name, FileAccess mode) =>
        new FileStream(new SafeFileHandle((IntPtr)int.Parse(Environment.GetEnvironmentVariable(name)!), false), mode);
    static readonly StreamWriter Send = new(Pipe("LINNEX_CALL_FD", FileAccess.Write)) { AutoFlush = true };
    static readonly StreamReader Receive = new(Pipe("LINNEX_REPLY_FD", FileAccess.Read));
    static readonly Dictionary<string, object?> Current = new();
    // The default encoder writes every non-ASCII letter as six bytes and exhausts the frame limit.
    static readonly JsonSerializerOptions Wire = new()
    {
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    static object? Value(JsonElement e) => e.ValueKind switch
    {
        JsonValueKind.Object => ObjectValue(e),
        JsonValueKind.Array => ArrayValue(e),
        JsonValueKind.String => e.GetString(),
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        JsonValueKind.Number when e.TryGetInt64(out var i) => i,
        JsonValueKind.Number => e.GetDouble(),
        _ => null
    };

    static Dictionary<string, object?> ObjectValue(JsonElement e)
    {
        var result = new Dictionary<string, object?>();
        foreach (var property in e.EnumerateObject()) result[property.Name] = Value(property.Value);
        return result;
    }

    static List<object?> ArrayValue(JsonElement e)
    {
        var result = new List<object?>();
        foreach (var element in e.EnumerateArray()) result.Add(Value(element));
        return result;
    }

    sealed class Interrupted : Exception
    {
        public object? Body { get; }
        public Interrupted(object? body) { Body = body; }
    }

    public static Task<object?> Capability(string name, Dictionary<string, object?> kwargs)
    {
        lock (Send)
        {
            Send.WriteLine(JsonSerializer.Serialize(new Dictionary<string, object?>
            {
                ["name"] = name, ["kwargs"] = kwargs, ["state"] = name == "debug.line" ? new Dictionary<string,object?>() : Current
            }, Wire));
            using var document = JsonDocument.Parse(Receive.ReadLine()!);
            var reply = document.RootElement;
            if (reply.GetProperty("status").GetString() == "invalid_arguments")
                throw new ArgumentException(reply.GetProperty("detail").GetString());
            var next = reply.GetProperty("state");
            if (next.ValueKind == JsonValueKind.Object)
            {
                Current.Clear();
                foreach (var item in ObjectValue(next)) Current.Add(item.Key, item.Value);
            }
            if (reply.GetProperty("status").GetString() == "interrupt")
                throw new Interrupted(Value(reply.GetProperty("interrupt")));
            return Task.FromResult(Value(reply.GetProperty("result")));
        }
    }

    static object Failure(Exception error, int depth = 0)
    {
        var frames = new List<object>();
        foreach (var frame in new System.Diagnostics.StackTrace(error, true).GetFrames())
        {
            var method = frame.GetMethod();
            var owner = method?.DeclaringType;
            if (owner?.Assembly != typeof(UserCode).Assembly) continue;
            var function = method!.Name;
            if (function == "MoveNext" && owner.DeclaringType is Type parent)
            {
                foreach (var candidate in parent.GetMethods(System.Reflection.BindingFlags.DeclaredOnly |
                    System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic |
                    System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Static))
                {
                    if (Attribute.GetCustomAttribute(candidate, typeof(System.Runtime.CompilerServices.AsyncStateMachineAttribute))
                        is System.Runtime.CompilerServices.AsyncStateMachineAttribute a && a.StateMachineType == owner)
                    { function = candidate.Name; break; }
                }
            }
            if (function == nameof(InvokeSDK) || function == nameof(Main) || function == nameof(ResolveSDK)) continue;
            var line = frame.GetFileName() == "Main.cs" ? frame.GetFileLineNumber() : 0;
            frames.Add(new { function, line });
            if (frames.Count >= 65) break;
        }
        var causes = new List<object>();
        if (depth < 4 && error.InnerException != null) causes.Add(Failure(error.InnerException, depth+1));
        var text = error.Message;
        return new { kind="exception", exception_type=error.GetType().Name,
            message=text.Length>4096 ? text.Substring(0,4096) : text, frames, causes,
            truncated=depth==4 && error.InnerException!=null };
    }

    static void FinishSDK(Dictionary<string, object?> body)
    {
        var frame = "result " + JsonSerializer.Serialize(body, Wire);
        lock (Send) Send.WriteLine(frame);
    }

    static void FinishInterrupt(object? interrupt) =>
        FinishSDK(new() { ["status"] = "interrupted", ["state"] = Current, ["interrupt"] = interrupt });

    // Unqualified dispatch works for both static and instance entry points.
    Task<object?> InvokeSDK(Dictionary<string, object?> args) => ResolveSDK(ENTRYPOINT(args, Current));
    static Task<object?> ResolveSDK(object? result) => Task.FromResult(result);
    static async Task<object?> ResolveSDK<T>(Task<T> result) => await result;
    static async Task<object?> ResolveSDK<T>(ValueTask<T> result) => await result;

    public static async Task Main()
    {
        using var input = JsonDocument.Parse(Console.ReadLine()!);
        var args = ObjectValue(input.RootElement.GetProperty("args"));
        foreach (var item in ObjectValue(input.RootElement.GetProperty("state"))) Current.Add(item.Key, item.Value);
        if (Current.TryGetValue("variables", out var raw) && raw is Dictionary<string, object?> values)
            variables = values;
        Console.SetOut(Console.Error);
        try
        {
            var result = await new UserCode().InvokeSDK(args);
            var same = ReferenceEquals(result, Current);
            FinishSDK(new()
            {
                ["status"] = "completed", ["state"] = Current,
                ["state_returned"] = same, ["result"] = same ? null : result
            });
        }
        catch (FlowInterrupt error)
        {
            FinishInterrupt(new {kind = error.Body["kind"], body = error.Body});
        }
        catch (Interrupted error)
        {
            FinishInterrupt(error.Body);
        }
        catch (Exception error)
        {
            FinishSDK(new() { ["failure"] = Failure(error) });
        }
    }
}
