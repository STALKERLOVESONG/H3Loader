package io.github.stalkerlovesong.h3loader;

import java.io.IOException;

/** A problem with a message that is meant for the person using the app. */
public class H3Error extends IOException {
    public H3Error(String message) {
        super(message);
    }

    public H3Error(String message, Throwable cause) {
        super(message, cause);
    }
}
