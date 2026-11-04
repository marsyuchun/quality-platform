package com.qadiamond.backend;

import com.qadiamond.backend.core.*;
import com.qadiamond.backend.auth.Bootstrap;
import com.qadiamond.backend.sync.ExecutionLease;
import com.qadiamond.backend.cloud.CloudClient;
import com.qadiamond.backend.cloud.SourceService;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.*;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.context.ActiveProfiles;
import org.quartz.Scheduler;
import org.quartz.JobKey;
import tools.jackson.databind.ObjectMapper;
import java.net.*;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.atomic.*;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import static org.junit.jupiter.api.Assertions.*;
import static com.qadiamond.backend.core.Db.*;

@ActiveProfiles("local")
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "spring.datasource.url=jdbc:h2:mem:business-test;MODE=MySQL;DATABASE_TO_LOWER=TRUE;DB_CLOSE_DELAY=-1",
    "spring.quartz.auto-startup=false", "qa.runtime-dir=../.runtime/test-business",
    "qa.bootstrap.password=TestInitial123!", "qa.yunxiao.allow-private-endpoint=true"
})
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class BusinessFlowTest {
    @Value("${local.server.port}") int port;
    @Autowired Db db;@Autowired ObjectMapper json;@Autowired PasswordEncoder encoder;@Autowired Scheduler scheduler;
    @Autowired ExecutionLease leases;
    @Autowired SecretVault vault;@Autowired SourceService sources;
    static HttpServer fixture;
    static final AtomicInteger failPage=new AtomicInteger();
    static final AtomicBoolean failRelations=new AtomicBoolean();
    static final AtomicBoolean typedRelationResources=new AtomicBoolean(true);
    static final AtomicReference<String> requirementStatus=new AtomicReference<>("进行中"),taskStatus=new AtomicReference<>("待处理");
    static final AtomicLong requirementModified=new AtomicLong(System.currentTimeMillis()-3_600_000);
    static final AtomicInteger relationCalls=new AtomicInteger();
    static final AtomicInteger projectCalls=new AtomicInteger();
    static final AtomicBoolean repeatProjectPage=new AtomicBoolean();
    static volatile CountDownLatch blockedProjectPage,releaseProjectPage;
    String adminId;
    @BeforeAll static void fixture() throws Exception {
        fixture=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        ObjectMapper mapper=new ObjectMapper();
        fixture.createContext("/",exchange->{
            try {
                if(!"fixture-token".equals(exchange.getRequestHeaders().getFirst("x-yunxiao-token"))) {exchange.sendResponseHeaders(403,-1);return;}
                String path=exchange.getRequestURI().getPath();Object result;int total=0,page=1,size=1;
                if(path.endsWith("projects:search")||path.endsWith("workitems:search")) {
                    @SuppressWarnings("unchecked") Map<String,Object> body=mapper.readValue(exchange.getRequestBody(),Map.class);
                    page=((Number)body.get("page")).intValue();size=((Number)body.get("perPage")).intValue();
                    List<?> items;
                    if(path.endsWith("projects:search")) {
                        projectCalls.incrementAndGet();
                        if(page==2&&blockedProjectPage!=null) {blockedProjectPage.countDown();try{releaseProjectPage.await(10,TimeUnit.SECONDS);}catch(InterruptedException e){Thread.currentThread().interrupt();}}
                        items=repeatProjectPage.get()?List.of(project("p1","交易平台"),project("p1","交易平台"),project("p2","用户中心")):List.of(project("p1","交易平台"),project("p2","用户中心"));
                    }
                    else {
                        if(failPage.get()==page) {exchange.sendResponseHeaders(403,-1);return;}
                        String project=body.get("spaceId").toString();
                        items=project.equals("p1")?List.of(workitem("req1","Req","p1",requirementStatus.get(),requirementModified.get()),workitem("req2","Req","p1","待评审",System.currentTimeMillis()-7_200_000)):List.of(workitem("req3","Req","p2","待评审",System.currentTimeMillis()-7_200_000));
                    }
                    total=items.size();int from=Math.min((page-1)*size,total),to=Math.min(from+size,total);result=items.subList(from,to);
                    // 复现云效实际响应：末页仍给出 page+1，客户端必须按总数终止。
                    exchange.getResponseHeaders().add("x-total",String.valueOf(total));exchange.getResponseHeaders().add("x-total-pages",String.valueOf((total+size-1)/size));exchange.getResponseHeaders().add("x-next-page",String.valueOf(page+1));
                } else if(path.endsWith("relationRecords")) {
                    relationCalls.incrementAndGet();if(failRelations.get()){exchange.sendResponseHeaders(403,-1);return;}
                    String query=exchange.getRequestURI().getQuery();if(query==null||!query.startsWith("relationType=")){exchange.sendResponseHeaders(400,-1);return;}
                    if(path.contains("/req1/")&&query.endsWith("SUB")) result=List.of(Map.of("id","relation-record-1","resourceId","task1","resourceType",typedRelationResources.get()?"Task":"WORKITEM","relationType","SUB"));
                    else if(path.contains("/req1/")&&query.endsWith("ASSOCIATED")) result=List.of(Map.of("id","relation-record-2","resourceId","bug1","resourceType",typedRelationResources.get()?"Bug":"WORKITEM","relationType","ASSOCIATED"),Map.of("id","other-resource","resourceId","repository1","resourceType","CODE_REPOSITORY","relationType","ASSOCIATED"));
                    else result=List.of();
                } else if(path.endsWith("/task1")) result=workitem("task1","Task","p1",taskStatus.get(),System.currentTimeMillis()-1000);
                else if(path.endsWith("/bug1")) result=workitem("bug1","Bug","p1","处理中",System.currentTimeMillis()-1000);
                else {exchange.sendResponseHeaders(404,-1);return;}
                byte[] bytes=mapper.writeValueAsBytes(result);exchange.getResponseHeaders().add("Content-Type","application/json");exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);
            }catch(Exception e){exchange.sendResponseHeaders(500,-1);}finally{exchange.close();}
        });fixture.start();
    }
    @AfterAll static void stopFixture(){fixture.stop(0);}
    static Map<String,Object> project(String id,String name){return Map.of("id",id,"name",name,"customCode",id.toUpperCase(),"gmtModified","1700000000000","status",Map.of("name","进行中"));}
    static Map<String,Object> workitem(String id,String category,String project,String status,long modified){return Map.of("id",id,"categoryId",category,"space",Map.of("id",project),"subject",category+"-"+id,"serialNumber",id.toUpperCase(),"gmtModified",String.valueOf(modified),"gmtCreate","1700000000000","status",Map.of("displayName",status),"assignedTo",Map.of("name","测试成员"));}
    @BeforeEach void prepareAdmin(){var row=db.require("SELECT id FROM qd_user WHERE username='admin'");adminId=str(row,"id");db.update("UPDATE qd_user SET password_hash=?,must_change_password=FALSE,enabled=TRUE,admin_flag=TRUE WHERE id=?",encoder.encode("TestInitial123!"),adminId);}

    class Client {
        final HttpClient http=HttpClient.newBuilder().cookieHandler(new CookieManager(null,CookiePolicy.ACCEPT_ALL)).build();String token="",header="";
        HttpResponse<String> raw(String method,String path,Object body,boolean withCsrf) throws Exception {
            if(withCsrf&&token.isEmpty()) csrf();
            var builder=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+port+"/api"+path));
            if(body!=null) builder.header("Content-Type","application/json").method(method,HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)));else builder.method(method,HttpRequest.BodyPublishers.noBody());
            if(withCsrf) builder.header(header,token);return http.send(builder.build(),HttpResponse.BodyHandlers.ofString());
        }
        Map<String,Object> call(String method,String path,Object body,int status) throws Exception {
            var res=raw(method,path,body,!method.equals("GET"));assertEquals(status,res.statusCode(),path+": "+res.body());return json.readValue(res.body(),Map.class);
        }
        void csrf() throws Exception {var data=call("GET","/auth/csrf",null,200);token=str(data,"token");header=str(data,"headerName");}
        void login(String name,String password) throws Exception {csrf();call("POST","/auth/login",Map.of("username",name,"password",password),200);csrf();}
    }
    Client admin() throws Exception {var client=new Client();client.login("admin","TestInitial123!");return client;}
    @Test @Order(1) void authenticationCsrfPasswordAndLastAdmin() throws Exception {
        var client=new Client();client.call("GET","/projects",null,401);
        assertEquals(403,client.raw("POST","/auth/login",Map.of("username","admin","password","TestInitial123!"),false).statusCode());
        db.update("UPDATE qd_user SET must_change_password=TRUE WHERE id=?",adminId);client.login("admin","TestInitial123!");
        var gate=client.call("GET","/projects",null,403);assertEquals("PASSWORD_CHANGE_REQUIRED",gate.get("code"));
        client.call("POST","/auth/password",Map.of("oldPassword","TestInitial123!","newPassword","ChangedPassword123!"),200);
        client.call("GET","/auth/me",null,401);client.login("admin","ChangedPassword123!");
        client.call("PUT","/users/"+adminId+"/permissions",Map.of("roleCode","DEV","adminFlag",false,"projectIds",List.of()),400);
        client.call("PUT","/users/"+adminId+"/enabled",Map.of("enabled",false),400);
        assertFalse(bool(db.require("SELECT * FROM qd_user WHERE id=?",adminId),"mustChangePassword"));
    }
    @Test @Order(2) void projectBaselineIncrementalPagingFailureRetryAndRelations() throws Exception {
        var client=admin();String endpoint="http://127.0.0.1:"+fixture.getAddress().getPort();
        var saved=client.call("PUT","/source",Map.of("edition","CENTRAL","baseUrl",endpoint,"organizationId","test-org","token","fixture-token"),200);
        assertFalse(json.writeValueAsString(saved).contains("fixture-token"));assertFalse(saved.containsKey("credentialCipher"));
        assertFalse(str(db.require("SELECT * FROM qd_source WHERE id=?",saved.get("id")),"credentialCipher").contains("fixture-token"));
        client.call("POST","/source/verify",Map.of(),200);
        int callsBefore=projectCalls.get();var discovery=run(client,"discover");assertEquals("SUCCESS",discovery.get("status"));assertEquals(callsBefore+1,projectCalls.get());assertEquals(1,num(db.require("SELECT * FROM qd_run_project WHERE run_id=?",discovery.get("id")),"pageCount"));assertEquals(2,db.count("SELECT COUNT(*) FROM qd_project"));assertEquals(0,db.count("SELECT COUNT(*) FROM qd_project WHERE pipeline_enabled=TRUE"));
        assertEquals(0,num(run(client,"requirements"),"readCount"));
        String p1=str(db.require("SELECT id FROM qd_project WHERE external_id='p1'"),"id");
        client.call("PUT","/projects/"+p1+"/onboarding",Map.of("enabled",true),200);configure(client,"requirements","INCREMENTAL",List.of(),1);
        var first=run(client,"requirements");assertEquals("SUCCESS",first.get("status"));assertEquals(2,num(first,"createdCount"));
        var checkpoint=db.require("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='REQUIREMENT'",p1);long watermark=num(checkpoint,"watermark");
        assertTrue(bool(db.require("SELECT * FROM qd_run_project WHERE run_id=?",first.get("id")),"baseline"));
        requirementStatus.set("已完成");requirementModified.set(now()-100);var delta=run(client,"requirements");assertEquals("SUCCESS",delta.get("status"));assertEquals(1,num(delta,"updatedCount"));assertEquals(1,num(delta,"unchangedCount"));
        assertFalse(bool(db.require("SELECT * FROM qd_run_project WHERE run_id=?",delta.get("id")),"baseline"));
        watermark=num(db.require("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='REQUIREMENT'",p1),"watermark");
        failPage.set(2);var failed=run(client,"requirements");assertEquals("PARTIAL_FAILED",failed.get("status"));assertEquals(watermark,num(db.require("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='REQUIREMENT'",p1),"watermark"));failPage.set(0);
        var retry=client.call("POST","/runs/"+failed.get("id")+"/retry",Map.of(),200);var retried=waitRun(firstId(retry));assertEquals("SUCCESS",retried.get("status"));assertEquals(failed.get("id"),retried.get("retryOf"));assertEquals(2,db.count("SELECT COUNT(*) FROM qd_workitem WHERE category='Req'"));
        configure(client,"relations","INCREMENTAL",List.of(),1);var related=run(client,"relations");assertEquals("SUCCESS",related.get("status"));assertEquals(2,db.count("SELECT COUNT(*) FROM qd_relation"));assertTrue(relationCalls.get()>=6);
        var relationDetail=db.require("SELECT * FROM qd_run_project WHERE run_id=?",related.get("id"));assertEquals(1,num(relationDetail,"taskCount"));assertEquals(1,num(relationDetail,"bugCount"));
        assertEquals(1,db.count("SELECT COUNT(*) FROM qd_relation r JOIN qd_workitem w ON w.id=r.target_id WHERE w.external_id='task1' AND r.relation_type='SUB'"));
        String localRequirement=str(db.require("SELECT id FROM qd_workitem WHERE external_id='req1'"),"id");
        var requirementDetail=json.readTree(client.raw("GET","/requirements/"+localRequirement,null,false).body());assertEquals(2,requirementDetail.path("related").size());
        assertTrue(db.count("SELECT COUNT(*) FROM qd_run_log WHERE run_id=? AND message LIKE '%同步任务 1、缺陷 1%'",related.get("id"))>0);
        typedRelationResources.set(false);
        try {assertEquals("SUCCESS",run(client,"relations").get("status"));assertEquals(2,db.count("SELECT COUNT(*) FROM qd_relation"));}
        finally {typedRelationResources.set(true);}
        taskStatus.set("已完成");run(client,"relations");assertEquals("已完成",db.require("SELECT * FROM qd_workitem WHERE external_id='task1'").get("sourceStatus"));
        long relationMark=num(db.require("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='RELATION'",p1),"watermark");
        failRelations.set(true);assertEquals("PARTIAL_FAILED",run(client,"relations").get("status"));assertEquals(2,db.count("SELECT COUNT(*) FROM qd_relation"));assertEquals(relationMark,num(db.require("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='RELATION'",p1),"watermark"));failRelations.set(false);
        run(client,"relations");assertEquals(0,db.count("SELECT COUNT(*) FROM qd_workitem WHERE category='Req' AND relations_stale=TRUE"));
        client.call("PUT","/projects/"+p1+"/onboarding",Map.of("enabled",false),200);client.call("PUT","/projects/"+p1+"/onboarding",Map.of("enabled",true),200);
        int beforeBaselineCheck=relationCalls.get();assertEquals("PARTIAL_FAILED",run(client,"relations").get("status"));assertEquals(beforeBaselineCheck,relationCalls.get());assertEquals(2,db.count("SELECT COUNT(*) FROM qd_relation"));
        var baselineAgain=run(client,"requirements");assertTrue(bool(db.require("SELECT * FROM qd_run_project WHERE run_id=?",baselineAgain.get("id")),"baseline"));
        run(client,"discover");assertTrue(bool(db.require("SELECT * FROM qd_project WHERE id=?",p1),"pipelineEnabled"));
    }
    @Test @Order(3) void selectedScopePermissionsAndImmediateSessionRevocation() throws Exception {
        var admin=admin();String p1=str(db.require("SELECT id FROM qd_project WHERE external_id='p1'"),"id"),p2=str(db.require("SELECT id FROM qd_project WHERE external_id='p2'"),"id");
        admin.call("PUT","/projects/"+p2+"/onboarding",Map.of("enabled",true),200);configure(admin,"requirements","SELECTED",List.of(p1),1);
        var selected=run(admin,"requirements");assertEquals(1,db.count("SELECT COUNT(*) FROM qd_run_project WHERE run_id=?",selected.get("id")));assertEquals(0,db.count("SELECT COUNT(*) FROM qd_workitem WHERE project_id=?",p2));
        configure(admin,"requirements","FULL",List.of(),1);run(admin,"requirements");assertEquals(1,db.count("SELECT COUNT(*) FROM qd_workitem WHERE project_id=?",p2));
        var created=admin.call("POST","/users",Map.of("username","tester","displayName","测试用户","roleCode","QA","adminFlag",false,"projectIds",List.of(p1)),200);String userId=str(created,"id");
        assertFalse(str(db.require("SELECT * FROM qd_user WHERE id=?",userId),"passwordHash").contains(str(created,"temporaryPassword")));
        db.update("UPDATE qd_user SET must_change_password=FALSE WHERE id=?",userId);var user=new Client();user.login("tester",str(created,"temporaryPassword"));
        assertEquals(1,num(user.call("GET","/projects",null,200),"total"));user.call("GET","/source",null,403);user.call("POST","/jobs/requirements/run",Map.of(),403);
        String deniedRequirement=str(db.require("SELECT id FROM qd_workitem WHERE project_id=?",p2),"id");user.call("GET","/requirements/"+deniedRequirement,null,404);
        var visible=user.call("GET","/runs/"+selected.get("id"),null,200);assertFalse(visible.containsKey("configSnapshot"));
        @SuppressWarnings("unchecked") Map<String,Object> visibleProjects=(Map<String,Object>)visible.get("projects");assertEquals(1,num(visibleProjects,"total"));
        admin.call("PUT","/users/"+userId+"/enabled",Map.of("enabled",false),200);user.call("GET","/auth/me",null,401);
        admin.call("PUT","/users/"+userId+"/enabled",Map.of("enabled",true),200);user.login("tester",str(created,"temporaryPassword"));
        var reset=admin.call("POST","/users/"+userId+"/reset-password",Map.of(),200);user.call("GET","/auth/me",null,401);assertNotEquals(created.get("temporaryPassword"),reset.get("temporaryPassword"));
        user.login("tester",str(reset,"temporaryPassword"));assertTrue(bool(user.call("GET","/auth/me",null,200),"mustChangePassword"));
        db.update("UPDATE qd_user SET must_change_password=FALSE WHERE id=?",userId);
        admin.call("PUT","/users/"+userId+"/permissions",Map.of("roleCode","PM","adminFlag",false,"projectIds",List.of(p2)),200);
        user.call("GET","/auth/me",null,401);user.login("tester",str(reset,"temporaryPassword"));
        assertEquals("PM",user.call("GET","/auth/me",null,200).get("roleCode"));
        String previousRequirement=str(db.require("SELECT id FROM qd_workitem WHERE external_id='req1'"),"id");user.call("GET","/requirements/"+previousRequirement,null,404);
    }
    @Test @Order(4) void cronPersistenceScheduledOrchestrationAndLeaseExclusion() throws Exception {
        var admin=admin();admin.call("POST","/jobs/cron-preview",Map.of("expression","0 * * * *"),400);assertEquals(5,((List<?>)admin.call("POST","/jobs/cron-preview",Map.of("expression","0 0 * * * ?"),200).get("times")).size());
        for(String job:List.of("discover","requirements","relations")) configure(admin,job,"INCREMENTAL",List.of(),1);
        assertEquals(1,db.count("SELECT COUNT(*) FROM qrtz_job_details WHERE job_group='qd-sync'"));
        long before=db.count("SELECT COUNT(*) FROM qd_run WHERE trigger_type='SCHEDULED'");
        JobKey key=scheduler.getJobKeys(org.quartz.impl.matchers.GroupMatcher.jobGroupEquals("qd-sync")).iterator().next();scheduler.triggerJob(key);scheduler.start();
        long deadline=now()+15_000;while(now()<deadline&&db.count("SELECT COUNT(*) FROM qd_run WHERE trigger_type='SCHEDULED'")<before+3) Thread.sleep(100);scheduler.standby();
        assertEquals(before+3,db.count("SELECT COUNT(*) FROM qd_run WHERE trigger_type='SCHEDULED'"));
        for(var row:db.rows("SELECT id FROM qd_run WHERE trigger_type='SCHEDULED' ORDER BY started_at DESC LIMIT 3")) assertEquals("SUCCESS",waitRun(str(row,"id")).get("status"));
        var source=db.require("SELECT id FROM qd_source LIMIT 1");db.update("UPDATE qd_execution_lock SET owner_id=?,expires_at=? WHERE lock_name=?",id(),now()+60_000,"source:"+source.get("id"));
        assertEquals("SKIPPED",run(admin,"requirements").get("status"));db.update("UPDATE qd_execution_lock SET expires_at=0");
    }
    @Test @Order(5) void changedCredentialForcesBaselineAndLeaseOwnerCannotCommitAfterTakeover() throws Exception {
        var client=admin();var before=db.require("SELECT * FROM qd_source LIMIT 1");
        var input=new LinkedHashMap<String,Object>();input.put("edition",before.get("edition"));input.put("baseUrl",before.get("baseUrl"));input.put("organizationId",before.get("organizationId"));input.put("token","");
        client.call("PUT","/source",input,200);assertEquals(num(before,"configVersion"),num(db.require("SELECT * FROM qd_source LIMIT 1"),"configVersion"));
        input.put("token","fixture-token");client.call("PUT","/source",input,200);
        assertEquals(num(before,"configVersion")+1,num(db.require("SELECT * FROM qd_source LIMIT 1"),"configVersion"));
        var run=run(client,"requirements");assertEquals("SUCCESS",run.get("status"));
        for(var project:db.rows("SELECT * FROM qd_run_project WHERE run_id=?",run.get("id"))) assertTrue(bool(project,"baseline"));
        String lock="test-fencing",first=leases.acquire(lock);assertNotNull(first);assertNull(leases.acquire(lock));
        db.update("UPDATE qd_execution_lock SET expires_at=0 WHERE lock_name=?",lock);String second=leases.acquire(lock);assertNotEquals(first,second);
        assertThrows(Problem.class,()->leases.guard(lock,first,()->{db.update("UPDATE qd_setting SET setting_value='unsafe' WHERE setting_key='security-lock'");return null;}));
        assertEquals("1",db.require("SELECT * FROM qd_setting WHERE setting_key='security-lock'").get("settingValue"));leases.release(lock,second);
    }
    @Test @Order(6) void stopInterruptsCurrentRequestCancelsQueuedStagesAndReleasesLease() throws Exception {
        var client=admin();configure(client,"discover","INCREMENTAL",List.of(),1);
        long checkpointBefore=num(db.require("SELECT MAX(watermark) AS watermark FROM qd_checkpoint"),"watermark");
        long availableBefore=db.count("SELECT COUNT(*) FROM qd_project WHERE available=TRUE");
        blockedProjectPage=new CountDownLatch(1);releaseProjectPage=new CountDownLatch(1);
        try {
            var accepted=client.call("POST","/jobs/scan",Map.of(),200);String first=firstId(accepted);
            assertTrue(blockedProjectPage.await(5,TimeUnit.SECONDS),"同步未进入第二页请求");
            var jobs=json.readTree(client.raw("GET","/jobs",null,false).body());assertEquals(first,jobs.get(0).path("activeRun").path("id").asString());
            db.update("UPDATE qd_user SET password_hash=?,must_change_password=FALSE,auth_version=auth_version+1 WHERE username='tester'",encoder.encode("Permission12345!"));
            var regular=new Client();regular.login("tester","Permission12345!");regular.call("POST","/runs/"+first+"/cancel",Map.of(),403);
            assertEquals("RUNNING",db.require("SELECT status FROM qd_run WHERE id=?",first).get("status"));
            client.call("POST","/runs/"+first+"/cancel",Map.of(),200);
            long deadline=now()+5000;while(now()<deadline&&db.count("SELECT COUNT(*) FROM qd_run WHERE batch_id=? AND status IN ('QUEUED','RUNNING','CANCELLING')",accepted.get("batchId"))>0) Thread.sleep(50);
            assertEquals(0,db.count("SELECT COUNT(*) FROM qd_run WHERE batch_id=? AND status<>'CANCELLED'",accepted.get("batchId")));
            assertEquals(1,num(db.require("SELECT * FROM qd_run WHERE id=?",first),"readCount"));
            assertEquals(availableBefore,db.count("SELECT COUNT(*) FROM qd_project WHERE available=TRUE"));
            assertEquals(checkpointBefore,num(db.require("SELECT MAX(watermark) AS watermark FROM qd_checkpoint"),"watermark"));
            assertEquals(1,num(db.require("SELECT * FROM qd_run_project WHERE run_id=?",first),"pageCount"));
            assertEquals(0,db.count("SELECT COUNT(*) FROM qd_execution_lock WHERE expires_at>?",now()));
        } finally {releaseProjectPage.countDown();blockedProjectPage=null;}
        var success=run(client,"discover");assertEquals("SUCCESS",success.get("status"));
        client.call("POST","/runs/"+success.get("id")+"/cancel",Map.of(),200);assertEquals("SUCCESS",db.require("SELECT status FROM qd_run WHERE id=?",success.get("id")).get("status"));
        int calls=projectCalls.get();repeatProjectPage.set(true);
        try {var repeated=run(client,"discover");assertEquals("FAILED",repeated.get("status"));assertEquals(calls+2,projectCalls.get());assertEquals(availableBefore,db.count("SELECT COUNT(*) FROM qd_project WHERE available=TRUE"));}
        finally {repeatProjectPage.set(false);}
    }
    @Test @Order(7) void correctingConsoleAddressPreservesTokenOnlyForSameCentralOrganization() throws Exception {
        var client=admin();String legacy=id(),cipher=vault.encrypt("fixture-retained-token");
        db.update("INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at) VALUES(?,?,?,?,?,?)",legacy,"CENTRAL","https://devops.aliyun.com","retention-org",cipher,now());
        db.update("UPDATE qd_setting SET setting_value=? WHERE setting_key='active-source'",legacy);
        client.call("PUT","/source",Map.of("edition","CENTRAL","baseUrl",CloudClient.CENTRAL_ENDPOINT,"organizationId","different-org","token",""),400);
        var saved=client.call("PUT","/source",Map.of("edition","CENTRAL","baseUrl",CloudClient.CENTRAL_ENDPOINT,"organizationId","retention-org","token",""),200);
        assertEquals(CloudClient.CENTRAL_ENDPOINT,saved.get("baseUrl"));assertTrue(bool(saved,"tokenConfigured"));assertFalse(saved.containsKey("credentialCipher"));
        assertEquals("fixture-retained-token",sources.source().token());assertEquals(cipher,db.require("SELECT * FROM qd_source WHERE id=?",legacy).get("credentialCipher"));
        long version=num(saved,"configVersion");
        db.update("UPDATE qd_source SET credential_cipher=? WHERE id=?",vault.encrypt("fixture-latest-token"),legacy);
        db.update("UPDATE qd_setting SET setting_value=? WHERE setting_key='active-source'",legacy);
        var correctedAgain=client.call("PUT","/source",Map.of("edition","CENTRAL","baseUrl",CloudClient.CENTRAL_ENDPOINT,"organizationId","retention-org","token",""),200);
        assertEquals(saved.get("id"),correctedAgain.get("id"));assertEquals(version+1,num(correctedAgain,"configVersion"));
        assertEquals("fixture-latest-token",sources.source().token());
        client.call("PUT","/source",Map.of("edition","REGION","baseUrl","https://instance.example.invalid","organizationId","","token",""),400);
        assertEquals("fixture-latest-token",sources.source().token());
    }
    void configure(Client client,String id,String mode,List<String> projects,int size) throws Exception {client.call("PUT","/jobs/"+id,Map.of("name",id,"syncMode",mode,"selectedProjects",projects,"cronExpression","0 0 * * * ?","enabled",true,"pageSize",size),200);}
    Map<String,Object> run(Client client,String job) throws Exception {return waitRun(firstId(client.call("POST","/jobs/"+job+"/run",Map.of(),200)));}
    String firstId(Map<String,Object> accepted){return ((List<?>)accepted.get("runIds")).get(0).toString();}
    Map<String,Object> waitRun(String id) throws Exception {long end=now()+20_000;while(now()<end){var row=db.require("SELECT * FROM qd_run WHERE id=?",id);if(!Set.of("QUEUED","RUNNING").contains(str(row,"status")))return row;Thread.sleep(100);}fail("任务未在测试时限内结束："+id);return Map.of();}
}
