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
        static object?[] Snapshot(object? value, int depth, ref int remaining)
        {
            remaining--;
            if (value is null) return ["null", null];
            var type = value.GetType();
            var name = type.Name.Split((char)96)[0];
            if (value is string text) {
                int end = text.Length;
                if (end > FLOW_DEBUG_TEXT) {
                    end = 0;
                    for (int i = 0; i < FLOW_DEBUG_TEXT && end < text.Length; i++)
                        end += char.IsSurrogatePair(text, end) ? 2 : 1;
                }
                return [name, text[..end], end < text.Length ? "partial" : "value", text.Length];
            }
            if (value is bool or char) return [name, value];
            if (value is double d && !double.IsFinite(d) || value is float f && !float.IsFinite(f)
                || value is long and (> 9007199254740991 or < -9007199254740991)
                || value is ulong and > 9007199254740991 or decimal)
                return [name, Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture), "numeric"];
            if (value is long or ulong or int or uint or short or ushort or byte or sbyte or double or float) return [name,value];
            var generic = type.IsGenericType ? type.GetGenericTypeDefinition() : null;
            if (generic == typeof(List<>) || type.IsSZArray) {
                var items = (System.Collections.IList)value;
                var output = new List<object?>();
                for (int i = 0; depth < FLOW_DEBUG_DEPTH && remaining > 0 && i < Math.Min(items.Count,FLOW_DEBUG_WIDTH); i++)
                    output.Add(Snapshot(items[i],depth+1,ref remaining));
                return [name,output,output.Count < items.Count ? "partial" : "value",items.Count];
            }
            var fields = new Dictionary<string,object?>();
            int count;
            if (generic == typeof(Dictionary<,>)) {
                var map = (System.Collections.IDictionary)value;
                count = map.Count;
                int visited = 0;
                foreach (System.Collections.DictionaryEntry e in map) {
                    if (depth >= FLOW_DEBUG_DEPTH || remaining <= 0 || visited++ >= FLOW_DEBUG_WIDTH) break;
                    if (e.Key is string key && key.Length <= FLOW_DEBUG_KEY) fields[key] = Snapshot(e.Value,depth+1,ref remaining);
                }
            } else if (type.Assembly == typeof(UserCode).Assembly) {
                count = 0;
                foreach (var field in type.GetFields(System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic)) {
                    var key = field.Name;
                    if (key.StartsWith("<") && key.EndsWith(">k__BackingField")) {
                        key = key[1..key.IndexOf('>')];
                        if (type.GetProperty(key)?.GetMethod?.IsPublic != true) continue;
                    } else if (!field.IsPublic) continue;
                    count++;
                    if (depth < FLOW_DEBUG_DEPTH && remaining > 0 && fields.Count < FLOW_DEBUG_WIDTH) fields[key] = Snapshot(field.GetValue(value),depth+1,ref remaining);
                }
            } else return [name,null,"unavailable"];
            return [name,fields,fields.Count < count ? "partial" : "value", count];
        }

        public void Line(int line, Dictionary<string,object?> values, params string[] pending)
        {
            if (depthLimit == 0 && !breakpoints.Contains(line)) return;
            var stack = new List<string>();
            for (DebugFrame? frame = this; frame != null && stack.Count < 64; frame = frame.parent)
                stack.Add(frame.name);
            if (stack.Count > depthLimit && !breakpoints.Contains(line)) return;
            int remaining = FLOW_DEBUG_NODES;
            foreach (var entry in values) values[entry.Key] = Snapshot(entry.Value,0,ref remaining);
            foreach (var key in pending) values[key] = new object?[]{"",null,"unassigned"};
            var plan = (Dictionary<string,object?>)Capability("debug.line", new() {["line"]=line, ["stack"]=stack, ["variables"]=values}).GetAwaiter().GetResult()!;
            depthLimit = (long)plan["depth"]!;
            breakpoints.Clear();
            foreach (var point in (List<object?>)plan["breakpoints"]!) breakpoints.Add((int)(long)point!);
        }
    }
}
