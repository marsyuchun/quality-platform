package com.qadiamond.backend.system;

import java.util.List;

import org.springframework.core.env.Environment;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api")
public class SystemController {
    private final Environment environment;

    public SystemController(Environment environment) {
        this.environment = environment;
    }

    @GetMapping("/health")
    public Health health() {
        // 应用存活检查；数据库模式的连接状态由 /actuator/health 提供。
        return new Health("UP", "qa-diamond-backend");
    }

    @GetMapping("/system/info")
    public SystemInfo info() {
        return new SystemInfo("QA Diamond", "0.1.0", System.getProperty("java.version"),
                List.of(environment.getActiveProfiles().length == 0
                        ? environment.getDefaultProfiles() : environment.getActiveProfiles()),
                environment.matchesProfiles("database"));
    }

    public record Health(String status, String service) { }

    public record SystemInfo(String application, String version, String javaVersion,
                             List<String> profiles, boolean databaseEnabled) { }
}
