package com.setminusx.ramsey.console;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.util.List;

@ConfigurationProperties("console")
public record ConsoleProperties(String db, String tokenFile, Collector collector) {

    public record Collector(boolean enabled, List<String> command, long intervalMs, long timeoutS) {
    }
}
