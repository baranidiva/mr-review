package com.example.config;

import java.io.FileInputStream;
import java.io.IOException;
import java.util.Properties;

public class TimeoutConfig {

    static Properties load(String path) {
        try (FileInputStream in = new FileInputStream(path)) {
            Properties props = new Properties();
            props.load(in);
            return props;
        } catch (IOException e) {
            return null;
        }
    }

    public static int timeoutSeconds(String path) {
        Properties props = load(path);
        return Integer.parseInt(props.getProperty("timeout.seconds"));
    }
}
