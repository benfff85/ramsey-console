package com.setminusx.ramsey.console;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Phone-home endpoints for workers (M4, M1, rented boxes). Writes need the token from console.token-file in an
 * X-Console-Token header; without that file every write is refused, so the public site stays read-only.
 *
 * <pre>
 * POST /api/hosts/{id}/heartbeat   {"name":"GB10 1804","kind":"vast","cores":20,"busy":19,"load":19.2,
 *                                   "jobs":[{"label":"run5","done":12,"total":40}],"notes":[]}
 * POST /api/events                 {"kind":"verdict","family":"y130_130-130-26_a21","result":"refuted",
 *                                   "host":"gb10-67011804","cpu_s":64.2,"detail":"300 s pass"}
 * </pre>
 */
@RestController
@RequestMapping("/api")
public class IngestController {

    private static final Pattern ID = Pattern.compile("[a-z0-9][a-z0-9-]{0,39}");
    private static final int MAX_BODY = 32 * 1024;

    private final ConsoleProperties props;
    private final Store store;
    private final LiveHub live;
    private final JsonMapper json;

    public IngestController(ConsoleProperties props, Store store, LiveHub live, JsonMapper json) {
        this.props = props;
        this.store = store;
        this.live = live;
        this.json = json;
    }

    @PostMapping("/hosts/{id}/heartbeat")
    public ResponseEntity<Map<String, Object>> heartbeat(@PathVariable String id,
                                                         @RequestHeader(value = "X-Console-Token", required = false) String token,
                                                         @RequestBody Map<String, Object> body) {
        ResponseEntity<Map<String, Object>> denied = check(token, body);
        if (denied != null) {
            return denied;
        }
        if (!ID.matcher(id).matches()) {
            return ResponseEntity.badRequest().body(Map.of("error", "host id must match " + ID.pattern()));
        }
        long v = store.heartbeat(id, body);
        live.publish(v);
        return ResponseEntity.ok(Map.of("ok", true, "version", v));
    }

    @PostMapping("/events")
    public ResponseEntity<Map<String, Object>> event(@RequestHeader(value = "X-Console-Token", required = false) String token,
                                                     @RequestBody Map<String, Object> body) {
        ResponseEntity<Map<String, Object>> denied = check(token, body);
        if (denied != null) {
            return denied;
        }
        Object fam = body.get("family");
        if (fam != null && !String.valueOf(fam).matches("[A-Za-z0-9_.-]{1,80}")) {
            return ResponseEntity.badRequest().body(Map.of("error", "bad family name"));
        }
        long v = store.pushEvent(body);
        live.publish(v);
        return ResponseEntity.ok(Map.of("ok", true, "version", v));
    }

    private ResponseEntity<Map<String, Object>> check(String token, Map<String, Object> body) {
        String expected;
        try {
            expected = Files.readString(Path.of(props.tokenFile())).strip();
        } catch (Exception e) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("error", "writes are disabled on this console"));
        }
        if (expected.isEmpty() || token == null || !MessageDigest.isEqual(
                expected.getBytes(StandardCharsets.UTF_8), token.strip().getBytes(StandardCharsets.UTF_8))) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "bad or missing X-Console-Token"));
        }
        if (json.writeValueAsString(body).length() > MAX_BODY) {
            return ResponseEntity.status(HttpStatus.CONTENT_TOO_LARGE).body(Map.of("error", "body over 32 KB"));
        }
        return null;
    }
}
