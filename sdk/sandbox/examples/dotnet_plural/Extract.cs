using System;
using System.IO;
using System.Reflection;

var zip = Assembly.Load("System.IO.Compression.ZipFile").GetType("System.IO.Compression.ZipFile", true)!;
var extract = zip.GetMethod("ExtractToDirectory", new[] { typeof(string), typeof(string) })!
    .CreateDelegate<Action<string, string>>();
extract("humanizer.nupkg", "package");
File.Copy("package/lib/net6.0/Humanizer.dll", "Humanizer.dll");
