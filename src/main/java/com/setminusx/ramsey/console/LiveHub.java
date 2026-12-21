package com.setminusx.ramsey.console;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * Server-sent events: each open page holds one stream and refetches when the data version moves (a collection, a
 * heartbeat or a pushed event). A comment every 25 s keeps proxies from closing an idle stream.
 */
@Component
public class LiveHub {

    private static final int MAX_STREAMS = 200;
    private final List<SseEmitter> emitters = new CopyOnWriteArrayList<>();

    public SseEmitter subscribe(long version) {
        SseEmitter e = new SseEmitter(0L);
        if (emitters.size() >= MAX_STREAMS) {
            e.complete();
            return e;
        }
        emitters.add(e);
        e.onCompletion(() -> emitters.remove(e));
        e.onTimeout(() -> emitters.remove(e));
        e.onError(t -> emitters.remove(e));
        send(e, SseEmitter.event().name("version").data(Long.toString(version)));
        return e;
    }

    public void publish(long version) {
        for (SseEmitter e : emitters) {
            send(e, SseEmitter.event().name("version").data(Long.toString(version)));
        }
    }

    @Scheduled(fixedRate = 25_000)
    void keepAlive() {
        for (SseEmitter e : emitters) {
            send(e, SseEmitter.event().comment("ka"));
        }
    }

    private void send(SseEmitter e, SseEmitter.SseEventBuilder ev) {
        try {
            e.send(ev);
        } catch (IOException | IllegalStateException ex) {
            emitters.remove(e);
            e.completeWithError(ex);
        }
    }
}
