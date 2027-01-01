using System;
using System.IO;
using System.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.Emit;
using Microsoft.CodeAnalysis.Text;
using System.Text;

var references = Directory.EnumerateFiles("/opt/references", "*.dll")
    .OrderBy(path => path)
    .Select(path => MetadataReference.CreateFromFile(path));
var program = CSharpCompilation.Create(
    Path.GetFileNameWithoutExtension(args[1]),
    new[] { CSharpSyntaxTree.ParseText(SourceText.From(File.ReadAllText(args[0]), Encoding.UTF8), path: Path.GetFileName(args[0])) },
    references, new CSharpCompilationOptions(OutputKind.ConsoleApplication,
        optimizationLevel: OptimizationLevel.Release, deterministic: true, concurrentBuild: false));
using var image = File.Create(args[1]);
var result = program.Emit(image, options: new EmitOptions(debugInformationFormat: DebugInformationFormat.Embedded));
foreach (var item in result.Diagnostics.Where(d => d.Severity == DiagnosticSeverity.Error))
    Console.Error.WriteLine(item);
return result.Success ? 0 : 1;
