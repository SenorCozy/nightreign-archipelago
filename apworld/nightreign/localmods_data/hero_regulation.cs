// Read and build a local mod with the player's installed Smithbox binder library.
using System;
using System.Collections;
using System.IO;
using System.Linq;
using System.Reflection;

class HeroRegulation {
    static object Field(object instance, string name) {
        return instance.GetType().GetProperty(name).GetValue(instance, null);
    }

    static byte[] Bytes(object entry) {
        object memory = Field(entry, "Bytes");
        return (byte[])memory.GetType().GetMethod("ToArray").Invoke(memory, null);
    }

    static void CompareFields(object original, object check, string skipped) {
        foreach (PropertyInfo property in original.GetType().GetProperties()) {
            if (property.Name != skipped && !Equals(property.GetValue(original, null), property.GetValue(check, null)))
                throw new InvalidDataException("Repacked binder differs at " + property.Name);
        }
    }

    static void Main(string[] args) {
        string smithbox = Path.GetFullPath(args[0]);
        AppDomain.CurrentDomain.AssemblyResolve += (s, e) => {
            string file = Path.Combine(smithbox, new AssemblyName(e.Name).Name + ".dll");
            return File.Exists(file) ? Assembly.LoadFrom(file) : null;
        };
        Assembly lib = Assembly.LoadFrom(Path.Combine(smithbox, "Andre.SoulsFormats.dll"));
        Type util = lib.GetType("SoulsFormats.SFUtil", true);
        var read = util.GetMethod("DecryptNightreignRegulation", new[] { typeof(string) });
        object binder = read.Invoke(null, new object[] { args[1] });
        var entries = (IList)Field(binder, "Files");
        if (args[2] == "extract") {
            for (int i = 4; i < args.Length; i++) {
                string name = args[i];
                if (Path.GetFileName(name) != name || !name.EndsWith(".param"))
                    throw new InvalidDataException("Unexpected member name");
                var entry = entries.Cast<object>().Single(e => Path.GetFileName((string)Field(e, "Name")) == name);
                File.WriteAllBytes(Path.Combine(args[3], name), Bytes(entry));
            }
            return;
        }
        // Arguments after the output path are (member name, original copy, replacement) triples.
        for (int n = 3; n < args.Length; n += 3) {
            string name = args[n];
            if (name != "EquipParamProtector.param" && name != "HeroStatusParam.param"
                    && name != "HeroParam.param" && name != "HeroOperationExplanationParam.param"
                    && name != "CharaInitParam.param"
                    && name != "SpEffectParam.param" && name != "PlayerCommonParam.param"
                    && name != "NpcParam.param" && name != "EquipParamGoods.param" && name != "AttachEffectParam.param")
                throw new InvalidDataException("Unsupported Hero Builder member " + name);
            object member = entries.Cast<object>().Single(e => Path.GetFileName((string)Field(e, "Name")) == name);
            byte[] original = Bytes(member), patch = File.ReadAllBytes(args[n + 2]);
            bool shotRows = name == "SpEffectParam.param" && patch.Length == original.Length + 2096
                && BitConverter.ToUInt16(patch, 10) == BitConverter.ToUInt16(original, 10) + 2
                && BitConverter.ToInt32(patch, 64 + 24 * BitConverter.ToUInt16(original, 10)) == 1000000064
                && BitConverter.ToInt32(patch, 88 + 24 * BitConverter.ToUInt16(original, 10)) == 1000000128;
            if ((patch.Length != original.Length && !shotRows) || !original.SequenceEqual(File.ReadAllBytes(args[n + 1])))
                throw new InvalidDataException("Unsupported member size or stock copy for " + name);
            var bytesProperty = member.GetType().GetProperty("Bytes");
            bytesProperty.SetValue(member, Activator.CreateInstance(bytesProperty.PropertyType, new object[] { patch }), null);
        }
        var compression = Field(binder, "Compression");
        var write = util.GetMethod("EncryptNightreignRegulation",
            new[] { typeof(string), binder.GetType(), compression.GetType() });
        write.Invoke(null, new object[] { args[2], binder, compression });
        object check = read.Invoke(null, new object[] { args[2] });
        CompareFields(binder, check, "Files");
        var actual = (IList)Field(check, "Files");
        if (entries.Count != actual.Count)
            throw new InvalidDataException("Repacked binder changed the number of entries.");
        for (int i = 0; i < entries.Count; i++) {
            CompareFields(entries[i], actual[i], "Bytes");
            if (!Bytes(entries[i]).SequenceEqual(Bytes(actual[i])))
                throw new InvalidDataException("Repacked binder changed " + Field(entries[i], "Name"));
        }
        Console.WriteLine("Verified " + actual.Count + " binder members and their metadata.");
    }
}
