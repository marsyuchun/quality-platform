package com.qadiamond.backend;

import com.qadiamond.backend.cloud.CloudClient;
import com.qadiamond.backend.core.Problem;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;

class CloudClientTest {
    private CloudClient.Page page(List<Map<String,String>> items,Map<String,String> headers,int page,int size) throws Exception {
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        byte[] body=new ObjectMapper().writeValueAsBytes(items);
        server.createContext("/",exchange->{headers.forEach((key,value)->exchange.getResponseHeaders().set(key,value));exchange.sendResponseHeaders(200,body.length);exchange.getResponseBody().write(body);exchange.close();});server.start();
        try {return new CloudClient(new ObjectMapper(),true).projects(new CloudClient.Source("test","CENTRAL","http://127.0.0.1:"+server.getAddress().getPort(),"org-test",1,"fixture-token"),page,size);}
        finally {server.stop(0);}
    }
    @Test void stopsAtActualCloudLastPageEvenWhenNextPageHeaderKeepsIncreasing() throws Exception {
        var items=new ArrayList<Map<String,String>>();for(int i=0;i<14;i++) items.add(Map.of("id","project-"+i));
        assertEquals(0,page(items,Map.of("x-next-page","2","x-page","1","x-per-page","200","x-total","14","x-total-pages","1"),1,200).next());
        assertEquals(0,page(List.of(),Map.of("x-next-page","21","x-page","20","x-per-page","200","x-total","14","x-total-pages","1"),20,200).next());
    }
    @Test void emptyAndShortPagesEndWhenTotalMetadataIsUnavailable() throws Exception {
        assertEquals(0,page(List.of(),Map.of("x-next-page","2"),1,200).next());
        assertEquals(0,page(List.of(Map.of("id","one")),Map.of("x-next-page","2"),1,200).next());
    }
    @Test void fullLastPageStopsAndServerPageSizeIsRespected() throws Exception {
        var items=List.of(Map.of("id","one"),Map.of("id","two"));
        assertEquals(0,page(items,Map.of("x-next-page","3","x-total","4","x-total-pages","2","x-per-page","2"),2,2).next());
        var capped=page(items,Map.of("x-next-page","2","x-total","5","x-total-pages","3","x-per-page","2"),1,200);
        assertEquals(2,capped.next());assertEquals(2,capped.pageSize());
        assertEquals(2,page(items,Map.of(),1,2).next());
    }
    @Test void inconsistentCountsAndRepeatedOrSkippedCursorsFailInsteadOfLoopingOrCompleting() throws Exception {
        var items=List.of(Map.of("id","one"),Map.of("id","two"));
        assertThrows(Problem.class,()->page(List.of(),Map.of("x-next-page","3","x-total","2","x-total-pages","2"),2,1));
        assertThrows(Problem.class,()->page(items,Map.of("x-next-page","1"),1,2));
        assertThrows(Problem.class,()->page(items,Map.of("x-next-page","3"),1,2));
        assertThrows(Problem.class,()->page(items,Map.of("x-page","1"),2,2));
    }
    @Test void rejectsConsoleAndUntrustedCentralHostsBeforeAnyRequest() {
        var client=new CloudClient(new ObjectMapper(),false);
        for(String endpoint:List.of("openapi-rdc.aliyuncs.com","http://openapi-rdc.aliyuncs.com","https://devops.aliyun.com","https://codeup.aliyun.com","https://openapi-rdc.aliyuncs.com.evil.invalid","https://openapi-rdc.aliyuncs.com@evil.invalid")) {
            Problem error=assertThrows(Problem.class,()->client.endpoint("CENTRAL",endpoint));
            assertEquals(400,error.status);assertEquals("INVALID_CENTRAL_ENDPOINT",error.code);
            assertTrue(error.getMessage().contains(CloudClient.CENTRAL_ENDPOINT));
        }
    }
    @Test void canonicalizesOfficialEndpointWithoutChangingRegionInstances() {
        var client=new CloudClient(new ObjectMapper(),true);
        assertTrue(CloudClient.isOfficialCentral("https://OPENAPI-RDC.aliyuncs.com:443/"));
        assertFalse(CloudClient.isOfficialCentral("http://openapi-rdc.aliyuncs.com"));
        assertEquals(CloudClient.CENTRAL_ENDPOINT,client.endpoint("CENTRAL","https://OPENAPI-RDC.aliyuncs.com:443/"));
        assertEquals(CloudClient.CENTRAL_ENDPOINT,client.endpoint("CENTRAL",""));
        assertEquals("https://instance.example.invalid",client.endpoint("REGION","https://instance.example.invalid/"));
    }
    @Test void sendsProjectSearchToEditionSpecificPathAndKeepsTokenOutOfUrl() throws Exception {
        var received=new ArrayList<String>();HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        server.createContext("/",exchange->{
            assertEquals("POST",exchange.getRequestMethod());
            assertEquals("fixture-private-token",exchange.getRequestHeaders().getFirst("x-yunxiao-token"));
            received.add(exchange.getRequestURI().toString());byte[] body="[]".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type","application/json");exchange.sendResponseHeaders(200,body.length);exchange.getResponseBody().write(body);exchange.close();
        });server.start();
        try {
            var client=new CloudClient(new ObjectMapper(),true);String endpoint="http://127.0.0.1:"+server.getAddress().getPort();
            client.projects(new CloudClient.Source("test","CENTRAL",endpoint,"org-test",1,"fixture-private-token"),1,1);
            client.projects(new CloudClient.Source("test","REGION",endpoint,"",1,"fixture-private-token"),1,1);
            assertEquals(List.of("/oapi/v1/projex/organizations/org-test/projects:search","/oapi/v1/projex/projects:search"),received);
        } finally {server.stop(0);}
    }
    @Test void upstream404ExplainsConfigurationChecksWithoutReflectingSecretBody() throws Exception {
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        server.createContext("/",exchange->{byte[] body="untrusted fixture-private-token".getBytes(StandardCharsets.UTF_8);exchange.sendResponseHeaders(404,body.length);exchange.getResponseBody().write(body);exchange.close();});server.start();
        try {
            var client=new CloudClient(new ObjectMapper(),true);
            var source=new CloudClient.Source("test","CENTRAL","http://127.0.0.1:"+server.getAddress().getPort(),"org-test",1,"fixture-private-token");
            Problem error=assertThrows(Problem.class,()->client.projects(source,1,1));
            assertEquals("YUNXIAO_NOT_FOUND",error.code);assertTrue(error.getMessage().contains("组织"));assertFalse(error.getMessage().contains(source.token()));
        } finally {server.stop(0);}
    }
}
