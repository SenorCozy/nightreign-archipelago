using System;
using System.Collections;
using System.IO;
using System.Linq;
using System.Reflection;

// Compile the two borrowed Single Shot timelines from the supported local archives.
class HeroShot {
    static Assembly lib;
    static dynamic Read(string type, string path) {
        Type t = lib.GetType("SoulsFormats." + type, true);
        var read = t.GetMethod("Read", BindingFlags.Public | BindingFlags.FlattenHierarchy | BindingFlags.Static,
                               null, new[]{typeof(string)}, null);
        return read.Invoke(null, new object[]{path});
    }
    static dynamic Entry(dynamic binder, Func<dynamic,bool> match) {
        return ((IEnumerable)binder.Files).Cast<dynamic>().Single(match);
    }
    static byte[] Bytes(dynamic member) { return member.Bytes.ToArray(); }
    static void SetBytes(dynamic member, byte[] data) {
        PropertyInfo field = ((Type)member.GetType()).GetProperty("Bytes");
        field.SetValue(member, Activator.CreateInstance(field.PropertyType, new object[]{data}), null);
    }
    static void WriteTimelines(string source, string destination) {
        dynamic table = Read("TAE",source), copy = Read("TAE",source);
        foreach (int paid in new[]{620000,620005}) {
            dynamic animation = ((IEnumerable)copy.Animations).Cast<dynamic>().Single(a=>a.ID==paid);
            dynamic cost = ((IEnumerable)animation.Events).Cast<dynamic>().Single(e=>e.Type==1000);
            if (BitConverter.ToSingle((byte[])cost.GetParameterBytes(false),0)!=100f)
                throw new InvalidDataException("Unexpected Single Shot cost");
            object group=cost.Group;
            animation.Events.Remove(cost);
            if(group!=null && !((IEnumerable)animation.Events).Cast<dynamic>().Any(e=>Object.ReferenceEquals(e.Group,group)))
                ((IList)animation.EventGroups).Remove(group);
            animation.ID=(long)(paid+10);
            animation.MiniHeader.ImportsHKX=true;
            animation.MiniHeader.ImportHKXSourceAnimID=902000000+paid;
            table.Animations.Add(animation);
        }
        table.Write(destination);
    }
    static void Main(string[] args) {
        string smith=Path.GetFullPath(args[0]);
        AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{
            string path=Path.Combine(smith,new AssemblyName(e.Name).Name+".dll");
            return File.Exists(path)?Assembly.LoadFrom(path):null;};
        lib=Assembly.LoadFrom(Path.Combine(smith,"Andre.SoulsFormats.dll"));
        string work=args[1];
        dynamic behavior=Read("BND4",Path.Combine(work,"c0000.behbnd.raw"));
        dynamic graph=Entry((object)behavior,e=>e.ID==7000500);
        string graphFile=Path.Combine(work,"behavior.hkx");
        if(args[2]=="extract") {File.WriteAllBytes(graphFile,Bytes(graph));return;}
        SetBytes(graph,File.ReadAllBytes(graphFile));
        dynamic timelines=Read("BND4",Path.Combine(work,"c0000.anibnd.raw"));
        dynamic member=Entry((object)timelines,e=>((string)e.Name).EndsWith(@"\a902.tae",StringComparison.Ordinal));
        string original=Path.Combine(work,"original.tae"), revised=Path.Combine(work,"revised.tae");
        File.WriteAllBytes(original,Bytes(member));
        WriteTimelines(original,revised);
        SetBytes(member,File.ReadAllBytes(revised));
        dynamic motion=Read("BND4",Path.Combine(work,"c0000_a9x.anibnd.raw"));
        IList members=(IList)motion.Files;
        foreach(int paid in new[]{620000,620005}) {
            dynamic src=Entry((object)motion,e=>e.ID==1902000000+paid);
            int id=1902000000+paid+10;
            string name=((string)src.Name).Replace("a902_"+paid+".hkx","a902_"+(paid+10)+".hkx");
            dynamic alias=Activator.CreateInstance((Type)src.GetType(),new object[]{src.Flags,id,name,src.Bytes});
            alias.CompressionType=src.CompressionType;
            int position=0;
            while(position<members.Count && ((dynamic)members[position]).ID<id)position++;
            if(position<members.Count && ((dynamic)members[position]).ID==id)throw new InvalidDataException("Single Shot motion ID collision");
            members.Insert(position,alias);
        }
        dynamic compression=Enum.Parse(lib.GetType("SoulsFormats.DCX+Type",true),"None");
        behavior.Write(Path.Combine(work,"c0000.behbnd.changed"),compression);
        timelines.Write(Path.Combine(work,"c0000.anibnd.changed"),compression);
        motion.Write(Path.Combine(work,"c0000_a9x.anibnd.changed"),compression);
    }
}
