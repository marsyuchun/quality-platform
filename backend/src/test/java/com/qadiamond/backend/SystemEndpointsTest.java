package com.qadiamond.backend;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

@ActiveProfiles("local")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
    "spring.datasource.url=jdbc:h2:mem:system-test;MODE=MySQL;DATABASE_TO_LOWER=TRUE;DB_CLOSE_DELAY=-1",
    "qa.runtime-dir=../.runtime/test-system", "qa.bootstrap.password=TestInitial123!"
})
class SystemEndpointsTest {
    @Value("${local.server.port}")
    private int port;

    @Test
    void localModeStartsWithoutDatabaseAndReportsApplicationHealth() throws Exception {
        HttpResponse<String> response = get("/api/health");
        assertEquals(200, response.statusCode());
        assertTrue(response.body().contains("\"status\":\"UP\""));
        assertTrue(response.body().contains("\"service\":\"qa-diamond-backend\""));
        assertEquals(200, get("/actuator/health").statusCode());
    }

    @Test
    void systemInfoReportsJava17WithoutExposingConnectionConfiguration() throws Exception {
        HttpResponse<String> response = get("/api/system/info");
        assertEquals(200, response.statusCode());
        assertTrue(response.body().contains("\"javaVersion\":\"17."));
        assertTrue(response.body().contains("\"databaseEnabled\":false"));
        assertTrue(!response.body().contains("password") && !response.body().contains("jdbc:mysql"));
    }

    private HttpResponse<String> get(String path) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).GET().build();
        return HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
    }
}
