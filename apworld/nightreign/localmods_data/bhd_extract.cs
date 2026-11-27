// Minimal BHD5/BDT extractor for Elden Ring Nightreign game archives (read-only).
// Decrypts the .bhd header with the archive's RSA public key, looks files up by
// path hash, and AES-decrypts the encrypted ranges of each file read from the .bdt.
// Output files stay DCX-compressed; WitchyBND handles DCX/BND/FMG after this.
// C# 5 syntax so Windows PowerShell 5.1's Add-Type can compile it.
using System;
using System.Collections.Generic;
using System.IO;
using System.Numerics;
using System.Security.Cryptography;
using System.Text;

public static class BhdTool
{
    public class Key { public BigInteger N; public BigInteger E; public int K; }

    public class Entry
    {
        public ulong Hash; public int Padded; public int Unpadded;
        public long Offset; public long ShaOff; public long AesOff;
    }

    static int ReadLen(byte[] d, ref int p)
    {
        int b = d[p++];
        if (b < 0x80) return b;
        int n = b & 0x7F, len = 0;
        for (int i = 0; i < n; i++) len = (len << 8) | d[p++];
        return len;
    }

    static BigInteger ReadInt(byte[] d, ref int p)
    {
        if (d[p++] != 0x02) throw new Exception("ASN.1: expected INTEGER");
        int len = ReadLen(d, ref p);
        byte[] le = new byte[len + 1];
        for (int i = 0; i < len; i++) le[i] = d[p + len - 1 - i];
        p += len;
        return new BigInteger(le);
    }

    public static Key ParsePem(string pem)
    {
        string b64 = pem.Replace("-----BEGIN RSA PUBLIC KEY-----", "")
                        .Replace("-----END RSA PUBLIC KEY-----", "")
                        .Replace("\r", "").Replace("\n", "").Trim();
        byte[] d = Convert.FromBase64String(b64);
        int p = 0;
        if (d[p++] != 0x30) throw new Exception("ASN.1: expected SEQUENCE");
        ReadLen(d, ref p);
        Key k = new Key();
        k.N = ReadInt(d, ref p);
        k.E = ReadInt(d, ref p);
        byte[] nb = k.N.ToByteArray();
        int nl = nb.Length;
        if (nb[nl - 1] == 0) nl--;
        k.K = nl;
        return k;
    }

    // Raw RSA "public decrypt", BouncyCastle RsaEngine style: k-byte input blocks,
    // (k-1)-byte output blocks, left-padded with zeros.
    public static byte[] RsaDecrypt(byte[] enc, Key k, int maxBlocks)
    {
        int ib = k.K, ob = k.K - 1;
        MemoryStream ms = new MemoryStream();
        int blocks = 0;
        for (int off = 0; off + ib <= enc.Length; off += ib)
        {
            byte[] le = new byte[ib + 1];
            for (int i = 0; i < ib; i++) le[i] = enc[off + ib - 1 - i];
            BigInteger m = BigInteger.ModPow(new BigInteger(le), k.E, k.N);
            byte[] mle = m.ToByteArray();
            byte[] outb = new byte[ob];
            int n = Math.Min(mle.Length, ob);
            for (int i = 0; i < n; i++) outb[ob - 1 - i] = mle[i];
            ms.Write(outb, 0, ob);
            if (maxBlocks > 0 && ++blocks >= maxBlocks) break;
        }
        return ms.ToArray();
    }

    public static ulong Hash(string path)
    {
        string s = path.ToLowerInvariant().Replace('\\', '/');
        if (!s.StartsWith("/")) s = "/" + s;
        ulong h = 0;
        foreach (char c in s) h = unchecked(h * 0x85UL + (ulong)c);
        return h;
    }

    public static Dictionary<ulong, Entry> ParseBhd(byte[] d, out string info)
    {
        if (Encoding.ASCII.GetString(d, 0, 4) != "BHD5") throw new Exception("bad BHD5 magic");
        int bucketCount = BitConverter.ToInt32(d, 0x10);
        int bucketsOff = BitConverter.ToInt32(d, 0x14);
        int saltLen = BitConverter.ToInt32(d, 0x18);
        string salt = Encoding.ASCII.GetString(d, 0x1C, saltLen);
        Dictionary<ulong, Entry> dict = new Dictionary<ulong, Entry>();
        for (int b = 0; b < bucketCount; b++)
        {
            int cnt = BitConverter.ToInt32(d, bucketsOff + b * 8);
            int off = BitConverter.ToInt32(d, bucketsOff + b * 8 + 4);
            for (int i = 0; i < cnt; i++)
            {
                int p = off + i * 40;
                Entry e = new Entry();
                e.Hash = BitConverter.ToUInt64(d, p);
                e.Padded = BitConverter.ToInt32(d, p + 8);
                e.Unpadded = BitConverter.ToInt32(d, p + 12);
                e.Offset = BitConverter.ToInt64(d, p + 16);
                e.ShaOff = BitConverter.ToInt64(d, p + 24);
                e.AesOff = BitConverter.ToInt64(d, p + 32);
                dict[e.Hash] = e;
            }
        }
        info = "buckets=" + bucketCount + " salt=" + salt + " files=" + dict.Count;
        return dict;
    }

    public static byte[] ReadFile(FileStream bdt, byte[] bhd, Entry e)
    {
        byte[] data = new byte[e.Padded];
        bdt.Position = e.Offset;
        int r = 0;
        while (r < data.Length)
        {
            int n = bdt.Read(data, r, data.Length - r);
            if (n <= 0) break;
            r += n;
        }
        if (e.AesOff != 0)
        {
            int p = (int)e.AesOff;
            byte[] key = new byte[16];
            Array.Copy(bhd, p, key, 0, 16);
            int rc = BitConverter.ToInt32(bhd, p + 16);
            using (AesManaged aes = new AesManaged())
            {
                aes.Mode = CipherMode.ECB;
                aes.Padding = PaddingMode.None;
                aes.Key = key;
                using (ICryptoTransform dec = aes.CreateDecryptor())
                {
                    for (int i = 0; i < rc; i++)
                    {
                        long s = BitConverter.ToInt64(bhd, p + 20 + i * 16);
                        long en = BitConverter.ToInt64(bhd, p + 28 + i * 16);
                        if (s < 0 || en <= s) continue;
                        dec.TransformBlock(data, (int)s, (int)(en - s), data, (int)s);
                    }
                }
            }
        }
        if (e.Unpadded > 0 && e.Unpadded < data.Length) Array.Resize(ref data, e.Unpadded);
        return data;
    }
}
