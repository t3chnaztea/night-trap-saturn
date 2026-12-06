#!/usr/bin/env python3
"""Build the SCAT 1.1 $81 frame-hash reference with the installed .NET 11 SDK.

Download the SourceForge release into ignored build storage. SHA-256 is from
the upstream file catalog. Only the four VB source files needed by the host
are read. No bundled executable runs.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import zipfile

EXPECTED_SHA256 = "858cf4897c83a8e125d754cacdad7658a6244d86bd7de50a55132ca6a727dd5b"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("archive", type=Path)
parser.add_argument("work", type=Path)
args = parser.parse_args()
root = args.work.resolve()
root.mkdir(parents=True, exist_ok=True)
if any(root.iterdir()):
    parser.error("use an empty work directory for the reference build")
(root / "cli").mkdir()
with args.archive.open("rb") as stream:
    if hashlib.file_digest(stream, "sha256").hexdigest() != EXPECTED_SHA256:
        raise SystemExit("SCAT 1.1 SHA-256 mismatch")
archive = zipfile.ZipFile(args.archive)


def part(name, *ranges):
    """Keep the indicated inclusive source line ranges from the pinned archive."""
    lines = archive.read('SCAT/' + name + '.vb').decode('utf-8-sig').splitlines()
    return "".join("\n".join(lines[first - 1:last]) + "\n" for first, last in ranges)


def write(name, *pieces):
    (root / 'cli' / (name + '.vb')).write_text(''.join(pieces))

# The Windows form and overlay rendering require GDI. Keep only the 32X path.
write("Chunks",
      "Imports System.Drawing\nImports System.Diagnostics\n",
      part("SGAChunks", (1, 244)), "End Class\n",
      part("SGAChunks", (357, 399)), "End Class\n",
      part("SGAChunks", (482, 753), (837, 839), (853, 1958)), "End Namespace\n")

write("Reader", part("SGAFile", (1, 12), (26, 77), (154, 163)), """
Public ReadOnly Chunks As New List(Of Chunk81)
Public Sub New(path As String)
    Using br As New BinaryReader(System.IO.File.OpenRead(path))
        GetAllSectorHeaders(br)
        Format = GetFileFormat(br)
        If Format <> FileFormat.EarlyMegaCDor32X Then Throw New ArgumentException("Expected 32X SGA")
        GetAllChunks(br)
    End Using
End Sub
""", part("SGAFile", (243, 297), (344, 451), (723, 777)), """
Private Sub FinishRawChunk(ByRef rawChunk As RawChunk, position As Long)
    If rawChunk.Type = ChunkType.Video81 Then Chunks.Add(New Chunk81(rawChunk))
End Sub
End Class
End Namespace
""")
write("Extensions", part("Extensions", (1, 1), (4, 13)), "End Module\n",
      part("Extensions", (46, 57), (81, 109)), "End Module\n")

write("VDP", "Imports System.Drawing\nImports System.Threading.Tasks\n",
      part("Sega", (6, 33), (53, 134), (136, 189), (251, 292), (963, 1010)),
      "Public Function BgrBytes() As Byte()\n    Return PixelData\nEnd Function\n",
      part("Sega", (1011, 1020)))

archive.close()
write('Run', '''Imports System.Security.Cryptography
Module Entry
    Public Const CD_ROM_MODE1_BYTES_PER_SECTOR As Integer = 2048
    Public Const NUMBER_OF_SIMULTANEOUS_STREAMS_MAX As Integer = 16
    Sub Main(args As String())
        Dim source As New SGA.File(args(0))
        If source.Chunks.Count = 0 Then Throw New Exception("No $81 frames")
        Dim count As Integer = 0
        Using v As New Sega.Super32X.VDP()
            For Each frame In source.Chunks
                If frame.PaletteAsCRAM IsNot Nothing Then v.CRAM = frame.PaletteAsCRAM.Clone
                v.SizeInTiles = frame.SizeInTiles
                v.SizeInPixels = frame.SizeInPixels
                v.WriteToFrameBuffer(frame.FrameBufferData, 0)
                Dim rgb As Byte() = CType(v.BgrBytes.Clone(), Byte())
                For i As Integer = 0 To rgb.Length - 1 Step 3
                    Dim c = rgb(i)
                    rgb(i) = rgb(i + 2)
                    rgb(i + 2) = c
                Next
                Dim digest = Convert.ToHexString(SHA256.HashData(rgb)).ToLowerInvariant()
                Console.WriteLine($"{count} {frame.Timecode:X8} {v.SizeInPixels.Width} {v.SizeInPixels.Height} {digest}")
                count += 1
            Next
        End Using
    End Sub
End Module
''')
(root/'cli/reference.vbproj').write_text('''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <RootNamespace></RootNamespace>
    <UseSharedCompilation>false</UseSharedCompilation>
  </PropertyGroup>
</Project>
''')

for directory in ("tmp", "cli-home"):
    (root / directory).mkdir(exist_ok=True)
env = dict(os.environ, TMPDIR=str(root / "tmp"), DOTNET_CLI_HOME=str(root / "cli-home"),
           DOTNET_PROCESSOR_COUNT="2", DOTNET_GENERATE_ASPNET_CERTIFICATE="false",
           DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
subprocess.run(["nice", "dotnet", "build", "cli/reference.vbproj", "--disable-build-servers",
                "-m:1", "-c", "Release", "-v:q"], cwd=root, env=env, check=True)
print(root / "cli/bin/Release/net11.0/reference.dll")
