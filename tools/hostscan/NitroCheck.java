import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import java.util.jar.*;

/**
 * Runs Bitwig's own Nitro front end (parse + semantic analysis + code generation) on
 * plain-text sources, offline. Our own tool: the entry points are found by their
 * signatures, not by their (obfuscated, per-build) names.
 *
 * java -cp <this>:bitwig.jar:libs.jar NitroCheck <bitwig.jar> [-Dnitro.llvm.output=dir]
 *      [-Dnitro.sampleRate=48000] [-Dnitro.blockSize=1] file.nitro...
 * Output: "OK<TAB>path" or "ERROR<TAB>path<TAB>message", one line per source.
 */
public class NitroCheck {
    static Class<?> flagsC, settingsC, sourceC, atomC; static Method compile;
    static List<Constructor<?>> textCtors = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        scan(args[0]);
        Object flags = flagsC.getDeclaredConstructors()[0].newInstance(
            false, false, false, false, false, false, false, false, false, false, false, false);
        int block = Integer.getInteger("nitro.blockSize", 1);
        int rate = Integer.getInteger("nitro.sampleRate", 48000);
        Constructor<?> sk = null;
        for (Constructor<?> k : settingsC.getDeclaredConstructors()) if (k.getParameterCount() == 10) sk = k;
        sk.setAccessible(true);
        Object settings = sk.newInstance(0, 32, block, rate, 1.0, 0, 0, false, false, flags);
        Field uf = Class.forName("sun.misc.Unsafe").getDeclaredField("theUnsafe");
        uf.setAccessible(true);
        Object unsafe = uf.get(null);
        Object atom = unsafe.getClass().getMethod("allocateInstance", Class.class).invoke(unsafe, atomC);
        String llvmDir = System.getProperty("nitro.llvm.output");
        for (int i = 1; i < args.length; i++) {
            String path = Path.of(args[i]).toAbsolutePath().toString();
            byte[] text = Files.readAllBytes(Path.of(path));
            String result = null;
            for (Constructor<?> tc : textCtors) {           // the text source is one of two look-alikes
                try {
                    Object src = tc.newInstance(atom, text, path);
                    Object out = compile.invoke(null, path, src, settings,
                        new ArrayList<>(), new ArrayList<>(), new ArrayList<>(), new ArrayList<>(), path);
                    if (llvmDir != null) {
                        String ir = longestString(out);
                        if (ir != null) Files.writeString(Path.of(llvmDir, (i - 1) + ".ll"), ir);
                    }
                    result = "OK\t" + path + "\t(source class " + tc.getDeclaringClass().getName() + ")";
                    break;
                } catch (InvocationTargetException f) {
                    Throwable c = f.getCause();
                    while (c.getCause() != null && c.getCause() != c) c = c.getCause();
                    String msg = String.valueOf(c.getMessage()).replace('\n', ' ').replace('\t', ' ');
                    // the binary-AST look-alike answers plain text with a cipher error: keep the text one's
                    if (result == null || result.contains("cipher"))
                        result = "ERROR\t" + path + "\t" + c.getClass().getSimpleName() + ": " + msg
                               + "\t(source class " + tc.getDeclaringClass().getName() + ")";
                }
            }
            System.out.println(result);
        }
    }

    /** The compile result's longest String field: the emitted LLVM text, when there is one. */
    static String longestString(Object o) throws Exception {
        String best = null;
        for (Class<?> c = o.getClass(); c != null; c = c.getSuperclass())
            for (Field f : c.getDeclaredFields())
                if (f.getType() == String.class && !Modifier.isStatic(f.getModifiers())) {
                    f.setAccessible(true);
                    String s = (String) f.get(o);
                    if (s != null && (best == null || s.length() > best.length())) best = s;
                }
        return best;
    }

    static void scan(String jarPath) throws Exception {
        ClassLoader cl = NitroCheck.class.getClassLoader();
        List<Class<?>> cs = new ArrayList<>();
        try (JarFile jar = new JarFile(jarPath)) {
            for (Enumeration<JarEntry> e = jar.entries(); e.hasMoreElements();) {
                String n = e.nextElement().getName();
                if (!n.endsWith(".class") || n.contains("$")) continue;
                String cn = n.substring(0, n.length() - 6).replace('/', '.');
                if (!cn.startsWith("com.bitwig.nitro.") && cn.contains(".")) continue;
                try { cs.add(Class.forName(cn, false, cl)); } catch (Throwable t) { }
            }
        }
        for (Class<?> c : cs) {
            try {
                for (Constructor<?> k : c.getDeclaredConstructors()) {
                    Class<?>[] p = k.getParameterTypes();
                    if (p.length == 12 && Arrays.stream(p).allMatch(t -> t == boolean.class)
                            && c.getName().startsWith("com.bitwig.nitro.")) flagsC = c;
                }
                for (Method m : c.getDeclaredMethods()) {
                    Class<?>[] p = m.getParameterTypes();
                    if (Modifier.isStatic(m.getModifiers()) && p.length == 8 && p[0] == String.class
                            && p[1].getName().startsWith("com.bitwig.nitro.") && p[3] == List.class) {
                        compile = m; sourceC = p[1]; settingsC = p[2];
                    }
                }
            } catch (Throwable t) { }
        }
        for (Class<?> c : cs) {
            try {
                if (c.getSuperclass() != sourceC) continue;
                for (Constructor<?> k : c.getDeclaredConstructors()) {
                    Class<?>[] p = k.getParameterTypes();
                    if (p.length == 3 && p[1] == byte[].class && p[2] == String.class) {
                        k.setAccessible(true); textCtors.add(k); atomC = p[0];
                    }
                }
            } catch (Throwable t) { }
        }
        compile.setAccessible(true);
        System.err.println("entry points: flags=" + flagsC.getName() + " settings=" + settingsC.getName()
            + " compile=" + compile.getDeclaringClass().getName() + "." + compile.getName()
            + " source=" + sourceC.getName() + " atom=" + atomC.getName() + " text candidates=" + textCtors.size());
    }
}
