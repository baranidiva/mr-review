package com.example.metrics;

import java.util.HashMap;
import java.util.Map;
import org.springframework.stereotype.Service;

@Service
public class HitCounter {

    private final Map<String, Integer> counts = new HashMap<>();

    public void record(String path) {
        counts.put(path, counts.getOrDefault(path, 0) + 1);
    }

    public int count(String path) {
        return counts.getOrDefault(path, 0);
    }
}
