"""Build the two Confluence Single Shot routes from player-owned animation archives."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from . import hero_inputs, hero_shot_graph, icon_codec, localmods

# Stock envelope and verified uncompressed result for each native archive.
ARCHIVES = {
    "c0000.behbnd": ("d4a80fc4472d3486551c8bc01749dbf109a0f94b7dd02e7d06300ce92146fdaf",
                     "49bbd3137d1f5c6bacdf6e7ad377f4f8270543521563d8dbc425440cbfb23bc6"),
    "c0000.anibnd": ("610f553520e5127da7366fe6c619683acac11b7aee6f6b2450b8186af0b573e1",
                     "ecd835790c60b258eaf92ab747858a0622f37198e1564a54c0510669344792f4"),
    "c0000_a9x.anibnd": ("eda09b1adc8b5e1c2651a0b32c2e31bca9f8d96f1a59543c402a2ddc3f63232f",
                         "2eb0a6b0203df277f98d81429fe73ce679ed947c3701935f4900454744640832"),
}
ASSETS = tuple("chr/" + name + ".dcx" for name in ARCHIVES)


def build(game):
    smithbox = hero_inputs._smithbox()
    dotnet = shutil.which("dotnet")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not dotnet or not csc.is_file():
        raise ValueError("Single Shot needs the same .NET 10 and .NET Framework tools as Hero Builder.")
    codec = icon_codec.Kraken(game / "oo2core_9_win64.dll")
    env = dict(os.environ, PATH=str(smithbox)+os.pathsep+os.environ["PATH"])
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        base = work / "game"
        localmods.extract(game, base, ["/"+p for p in ASSETS], hero_inputs.log.info)
        for name, (digest, _) in ARCHIVES.items():
            source = (base / "chr" / (name+".dcx")).read_bytes()
            if hashlib.sha256(source).hexdigest() != digest:
                raise ValueError(f"Unsupported player animation archive {name}.")
            (work / (name+".raw")).write_bytes(icon_codec.dcx(source,codec.decode))
        code = work / "hero_shot.cs"
        code.write_bytes(localmods._data_file(code.name))
        helper = work / "HeroShot.exe"
        hero_inputs._run([str(csc),"/nologo","/out:"+str(helper),str(code)],work,env)
        helper.with_suffix(".runtimeconfig.json").write_text(json.dumps({"runtimeOptions":{
            "tfm":"net10.0","framework":{"name":"Microsoft.NETCore.App","version":"10.0.0"}}}))
        command = [dotnet,str(helper),str(smithbox),str(work)]
        hero_inputs._run(command+["extract"],work,env)
        graph = work / "behavior.hkx"
        hero_shot_graph.build_graph(graph,graph)
        hero_inputs._run(command+["build"],work,env)
        result = {}
        for name, (_, target) in ARCHIVES.items():
            raw = (work / (name+".changed")).read_bytes()
            if hashlib.sha256(raw).hexdigest() != target:
                raise ValueError(f"Could not reproduce the verified Single Shot archive {name}.")
            path = "chr/"+name+".dcx"
            result[path] = codec.pack((base/path).read_bytes(),raw,independent_blocks=True)
        return result
