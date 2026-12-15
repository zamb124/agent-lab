public sealed partial class UserCode
{
    public sealed class DebugFrame : IDisposable
    {
        static readonly System.Threading.AsyncLocal<DebugFrame?> CurrentFrame = new();
        readonly DebugFrame? parent = CurrentFrame.Value;
        static long depthLimit = 64;
        static readonly List<int> breakpoints = new();
        readonly string name;
        public DebugFrame([System.Runtime.CompilerServices.CallerMemberName] string caller = "")
        {
            name = caller;
            CurrentFrame.Value = this;
        }
        public void Dispose() => CurrentFrame.Value = parent;
        public void Line(int line, Dictionary<string,object?> values)
        {
            if (depthLimit == 0 && !breakpoints.Contains(line)) return;
            var stack = new List<string>();
            for (DebugFrame? frame = this; frame != null && stack.Count < 64; frame = frame.parent)
                stack.Add(frame.name);
            if (stack.Count > depthLimit && !breakpoints.Contains(line)) return;
            foreach (var entry in values)
                if (entry.Value is not (null or bool or string or int or long or double or float or decimal
                    or Dictionary<string,object?> or List<object?>))
                    values[entry.Key] = "<" + entry.Value.GetType().Name + ">";
            var plan = (Dictionary<string,object?>)Capability("debug.line", new() {["line"]=line, ["stack"]=stack, ["variables"]=values}).GetAwaiter().GetResult()!;
            depthLimit = (long)plan["depth"]!;
            breakpoints.Clear();
            foreach (var point in (List<object?>)plan["breakpoints"]!) breakpoints.Add((int)(long)point!);
        }
    }
}
