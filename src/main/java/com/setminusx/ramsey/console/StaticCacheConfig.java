package com.setminusx.ramsey.console;

import org.springframework.context.annotation.Configuration;
import org.springframework.http.CacheControl;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.time.Duration;

/** index.html names the current bundle, so it is revalidated on every load; hashed assets are cached for a year. */
@Configuration
public class StaticCacheConfig implements WebMvcConfigurer {

    private static final String STATIC = "classpath:/static/";

    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/index.html").addResourceLocations(STATIC).setCacheControl(CacheControl.noCache());
        registry.addResourceHandler("/assets/**").addResourceLocations(STATIC + "assets/")
                .setCacheControl(CacheControl.maxAge(Duration.ofDays(365)).cachePublic().immutable());
        registry.addResourceHandler("/*.svg", "/*.png", "/*.webmanifest").addResourceLocations(STATIC)
                .setCacheControl(CacheControl.maxAge(Duration.ofDays(1)));
    }
}
