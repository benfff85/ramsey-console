package com.setminusx.ramsey.console;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import tools.jackson.databind.json.JsonMapper;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * Runs the collector script on a fixed delay and loads its snapshot. The script only reads files, so a failed run
 * changes nothing: the site keeps the last good snapshot and shows the error and its age.
 */
@Service
public class CollectorService {

    private static final Logger log = LoggerFactory.getLogger(CollectorService.class);

    private final ConsoleProperties props;
    private final Store store;
    private final LiveHub live;
    private final JsonMapper json;

    public CollectorService(ConsoleProperties props, Store store, LiveHub live, JsonMapper json) {
        this.props = props;
        this.store = store;
        this.live = live;
        this.json = json;
    }

    @Scheduled(initialDelay = 2000, fixedDelayString = "${console.collector.interval-ms}")
    public void collect() {
        if (!props.collector().enabled()) {
            return;
        }
        long t0 = System.currentTimeMillis();
        Map<String, Object> status = new LinkedHashMap<>();
        status.put("started", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
        try {
            ProcessBuilder pb = new ProcessBuilder(props.collector().command());
            File err = File.createTempFile("console-collector", ".err");
            pb.redirectError(err);
            Process p = pb.start();
            byte[] out;
            try (InputStream in = p.getInputStream()) {
                ByteArrayOutputStream buf = new ByteArrayOutputStream(4 << 20);
                in.transferTo(buf);
                out = buf.toByteArray();
            }
            if (!p.waitFor(props.collector().timeoutS(), TimeUnit.SECONDS)) {
                p.destroyForcibly();
                throw new IllegalStateException("collector timed out");
            }
            String stderr = java.nio.file.Files.readString(err.toPath());
            err.delete();
            if (p.exitValue() != 0) {
                throw new IllegalStateException("collector exit " + p.exitValue() + ": " + tail(stderr));
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> snap = json.readValue(out, Map.class);
            Store.IngestResult r = store.ingest(snap);
            status.put("ok", true);
            status.put("families", r.families());
            status.put("changed", r.changed());
            status.put("events", r.events());
            if (!stderr.isBlank()) {
                status.put("warnings", tail(stderr));
            }
            log.info("collected: {} families, {} changed, {} events, {} ms", r.families(), r.changed(), r.events(),
                    System.currentTimeMillis() - t0);
        } catch (Exception e) {
            status.put("ok", false);
            status.put("error", String.valueOf(e.getMessage()));
            log.warn("collector failed: {}", e.toString());
        }
        status.put("ms", System.currentTimeMillis() - t0);
        status.put("finished", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
        store.collectionStatus(status);
        live.publish(store.version());
    }

    /** The last 400 characters of the collector's stderr, with the home folder hidden: the summary is public. */
    static String tail(String s) {
        s = s.strip().replace(System.getProperty("user.home"), "~");
        return s.length() > 400 ? s.substring(s.length() - 400) : s;
    }
}
