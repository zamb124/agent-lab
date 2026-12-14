using System;
using System.IO;
using System.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;

var references = Directory.EnumerateFiles("/opt/references", "*.dll")
    .OrderBy(path => path)
    .Select(path => MetadataReference.CreateFromFile(path));
var program = CSharpCompilation.Create(
    Path.GetFileNameWithoutExtension(args[1]),
    new[] { CSharpSyntaxTree.ParseText(File.ReadAllText(args[0]), path: args[0]) },
    references, new CSharpCompilationOptions(OutputKind.ConsoleApplication,
        optimizationLevel: OptimizationLevel.Release, deterministic: true, concurrentBuild: false));
var result = program.Emit(args[1]);
foreach (var item in result.Diagnostics.Where(d => d.Severity == DiagnosticSeverity.Error))
    Console.Error.WriteLine(item);
return result.Success ? 0 : 1;
