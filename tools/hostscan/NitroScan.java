import java.lang.reflect.*;
import java.util.*;
import java.util.jar.*;

/** Finds the Nitro front-end entry points in a Bitwig jar by their signatures (no class init). */
public class NitroScan {
    public static void main(String[] args) throws Exception {
        ClassLoader cl = NitroScan.class.getClassLoader();
        List<Class<?>> classes = new ArrayList<>();
        try (JarFile jar = new JarFile(args[0])) {
            for (Enumeration<JarEntry> e = jar.entries(); e.hasMoreElements();) {
                String n = e.nextElement().getName();
                if (!n.endsWith(".class") || n.contains("$")) continue;
                String cn = n.substring(0, n.length() - 6).replace('/', '.');
                boolean nitro = cn.startsWith("com.bitwig.nitro.");
                boolean top = !cn.contains(".");
                if (!nitro && !top) continue;
                try { classes.add(Class.forName(cn, false, cl)); } catch (Throwable t) { }
            }
        }
        System.out.println("loaded " + classes.size());
        for (Class<?> c : classes) {
            try {
                for (Constructor<?> k : c.getDeclaredConstructors()) {
                    Class<?>[] p = k.getParameterTypes();
                    if (p.length == 12 && Arrays.stream(p).allMatch(t -> t == boolean.class))
                        System.out.println("FLAGS12 " + c.getName());
                    if (p.length == 10 && p[0] == int.class && p[1] == int.class && p[2] == int.class && p[3] == int.class && p[4] == double.class)
                        System.out.println("SETTINGS " + c.getName() + " " + Arrays.toString(p));
                    if (p.length == 3 && p[1] == byte[].class && p[2] == String.class)
                        System.out.println("TEXTSRC " + c.getName() + " owner=" + p[0].getName() + " super=" + c.getSuperclass().getName() + " ifaces=" + Arrays.toString(c.getInterfaces()));
                }
                for (Method m : c.getDeclaredMethods()) {
                    Class<?>[] p = m.getParameterTypes();
                    if (Modifier.isStatic(m.getModifiers()) && p.length == 8 && p[0] == String.class)
                        System.out.println("COMPILE8 " + c.getName() + "." + m.getName() + " " + Arrays.toString(p) + " -> " + m.getReturnType().getName());
                }
            } catch (Throwable t) { }
        }
    }
}
