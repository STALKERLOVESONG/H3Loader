package io.github.stalkerlovesong.h3loader;

import java.io.IOException;
import java.io.InputStream;

/** The loader's own files: assets in the app, a folder in the tests. */
public interface Files {
    InputStream open(String path) throws IOException;

    /** File names in a folder, sorted. */
    String[] list(String folder) throws IOException;
}
