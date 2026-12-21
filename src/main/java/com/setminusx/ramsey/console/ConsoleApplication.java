package com.setminusx.ramsey.console;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.scheduling.annotation.EnableScheduling;

/**
 * Read-only console for the R(8,8) family search: every family's status, the techniques tried on it, its
 * certification level, and the machines doing the work. Data arrives two ways: a collector script that reads the
 * research results on this Mac every few minutes, and (later) workers posting heartbeats and events themselves.
 */
@SpringBootApplication
@EnableScheduling
@ConfigurationPropertiesScan
public class ConsoleApplication {

    public static void main(String[] args) {
        SpringApplication.run(ConsoleApplication.class, args);
    }
}
