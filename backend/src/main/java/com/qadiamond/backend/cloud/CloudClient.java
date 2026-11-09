package com.qadiamond.backend.cloud;

import com.qadiamond.backend.core.*;
import org.springframework.stereotype.Component;
import org.springframework.beans.factory.annotation.Value;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.JsonNode;
import java.net.*;
import java.net.http.*;
import java.time.*;
import java.util.*;

@Component
public class CloudClient {
    public static final String CENTRAL_ENDPOINT="https://openapi-rdc.aliyuncs.com";
    public record Source(String id,String edition,String baseUrl,String organizationId,long version,String token) {
        public String apiPath() { return "/oapi/v1/projex"+(edition.equals("CENTRAL")?"/organizations/"+encode(organizationId):""); }
        public String prefix() { return baseUrl+apiPath(); }
        public Map<String,Object> snapshot() { return Map.of("id",id,"edition",edition,"baseUrl",baseUrl,"organizationId",organizationId,"version",version); }
    }
    public record Page(List<JsonNode> items,int next,long total,int totalPages,int pageSize) { }
    private final HttpClient http=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).followRedirects(HttpClient.Redirect.NEVER).build();
    private final ObjectMapper json;private final boolean allowPrivate;
    public CloudClient(ObjectMapper json,@Value("${qa.yunxiao.allow-private-endpoint:false}") boolean allowPrivate) {this.json=json;this.allowPrivate=allowPrivate;}
    public static String encode(String value) { return URLEncoder.encode(value,java.nio.charset.StandardCharsets.UTF_8).replace("+","%20"); }
    public static boolean isOfficialCentral(String value) {
        try {
            URI uri=URI.create(value.trim());
            return "https".equalsIgnoreCase(uri.getScheme())&&"openapi-rdc.aliyuncs.com".equalsIgnoreCase(uri.getHost())
                &&(uri.getPort()==-1||uri.getPort()==443)&&uri.getUserInfo()==null&&uri.getRawQuery()==null&&uri.getRawFragment()==null
                &&(uri.getPath().isEmpty()||uri.getPath().equals("/"));
        } catch(Exception e) {return false;}
    }
    public String endpoint(String edition,String value) {
        String candidate=value==null?"":value.trim();
        if(edition.equals("CENTRAL")) {
            if(candidate.isEmpty()||isOfficialCentral(candidate)) candidate=CENTRAL_ENDPOINT;
            else if(!allowPrivate) throw new Problem(400,"INVALID_CENTRAL_ENDPOINT","中心版服务接入点应为 "+CENTRAL_ENDPOINT+"，请勿填写 devops.aliyun.com 等控制台地址");
        }
        return validateEndpoint(candidate);
    }
    public String validateEndpoint(String value) {
        try {
            URI uri=URI.create(value.trim());String host=uri.getHost();
            if(host==null||uri.getUserInfo()!=null||uri.getRawQuery()!=null||uri.getRawFragment()!=null||!(uri.getPath().isEmpty()||uri.getPath().equals("/"))) throw new IllegalArgumentException();
            if(!uri.getScheme().equals("https")&&!(allowPrivate&&uri.getScheme().equals("http"))) throw new Problem(400,"服务接入点必须使用 HTTPS");
            if(!allowPrivate) for(InetAddress address:InetAddress.getAllByName(host)) {
                if(address.isAnyLocalAddress()||address.isLoopbackAddress()||address.isLinkLocalAddress()||address.isSiteLocalAddress()||address.isMulticastAddress()||address.getHostAddress().startsWith("fc")||address.getHostAddress().startsWith("fd")) throw new Problem(400,"服务接入点不能指向内网或本机地址");
            }
            return uri.getScheme()+"://"+uri.getRawAuthority();
        } catch(Problem e) {throw e;} catch(Exception e) {throw new Problem(400,"服务接入点格式无效或域名无法解析");}
    }
    public Page projects(Source source,int page,int size) { return page(source,"/projects:search",Map.of("page",page,"perPage",size,"orderBy","gmtCreate","sort","asc"),page,size); }
    public Page requirements(Source source,String project,int page,int size,String conditions) {
        var body=new LinkedHashMap<String,Object>();body.put("category","Req");body.put("spaceId",project);body.put("spaceType","Project");body.put("page",page);body.put("perPage",size);body.put("orderBy","gmtCreate");body.put("sort","asc");
        if(conditions!=null) body.put("conditions",conditions);return page(source,"/workitems:search",body,page,size);
    }
    private Page page(Source source,String path,Object body,int page,int size) {
        var response = request(source, path, body);
        JsonNode data;
        try {
            data = json.readTree(response.body());
        } catch (JacksonException e) {
            throw new Problem(502, "云效分页响应格式不符合预期");
        }
        if (data == null || !data.isArray()) throw new Problem(502, "云效分页响应格式不符合预期");
        var items=new ArrayList<JsonNode>();data.forEach(items::add);
        var headers=response.headers();int totalPages=integer(headers.firstValue("x-total-pages").orElse("0"));long total=longValue(headers.firstValue("x-total").orElse("0"));
        int reportedPage=integer(headers.firstValue("x-page").orElse("0"));
        if(reportedPage>0&&reportedPage!=page) throw new Problem(502,"云效返回的页码与请求不一致，已停止继续分页");
        int effectiveSize=integer(headers.firstValue("x-per-page").orElse("0"));if(effectiveSize<=0) effectiveSize=size;
        // 云效在末页甚至空页也可能返回 x-next-page=当前页+1，不能仅凭它继续请求。
        boolean reachedEnd=(totalPages>0&&page>=totalPages)||(total>0&&(long)page*effectiveSize>=total);
        boolean remaining=totalPages>page||total>(long)page*effectiveSize;
        long returnedThrough=(long)(page-1)*effectiveSize+items.size();
        if((items.isEmpty()&&(total>returnedThrough||totalPages>page))||(reachedEnd&&total>returnedThrough)) throw new Problem(502,"云效分页返回条数与总数不一致，已停止扫描且不提交成功进度");
        int next=0;
        if(!reachedEnd) {
            if(items.isEmpty()) {
                if(remaining) throw new Problem(502,"云效在声明的总页数结束前返回空页，已停止扫描且不提交成功进度");
            } else if(remaining||items.size()>=effectiveSize) {
                String raw=headers.firstValue("x-next-page").orElse("").trim();
                if(raw.isEmpty()||raw.equals("0")||raw.equals("-1")) next=remaining||headers.firstValue("x-next-page").isEmpty()?page+1:0;
                else {
                    try {next=Integer.parseInt(raw);}catch(NumberFormatException e){throw new Problem(502,"云效返回了无效的下一页页码，已停止继续分页");}
                    if(next!=page+1) throw new Problem(502,"云效返回了重复或跳跃的分页游标，已停止继续分页");
                }
            }
        }
        return new Page(items,next,total,totalPages,effectiveSize);
    }
    public List<JsonNode> relations(Source source,String item,String type) {
        var result=json.readTree(request(source,"/workitems/"+encode(item)+"/relationRecords?relationType="+type,null).body());
        if(!result.isArray()) throw new Problem(502,"云效关联响应格式不符合预期");var items=new ArrayList<JsonNode>();result.forEach(items::add);return items;
    }
    public JsonNode workitem(Source source,String id) {
        var result=json.readTree(request(source,"/workitems/"+encode(id),null).body());if(!result.isObject()) throw new Problem(502,"云效工作项响应格式不符合预期");return result;
    }
    private HttpResponse<String> request(Source source,String path,Object body) {
        // 每次请求重新检查解析结果；访问令牌只出现在请求头中，不进入日志或执行快照。
        String prefix=endpoint(source.edition(),source.baseUrl())+source.apiPath();
        for(int attempt=0;attempt<3;attempt++) {
            try {
                var builder=HttpRequest.newBuilder(URI.create(prefix+path)).timeout(Duration.ofSeconds(30)).header("x-yunxiao-token",source.token()).header("Accept","application/json");
                if(body!=null) builder.header("Content-Type","application/json").POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)));else builder.GET();
                var response=http.send(builder.build(),HttpResponse.BodyHandlers.ofString());int code=response.statusCode();
                if(code>=200&&code<300) {if(response.body().length()>16_000_000) throw new Problem(502,"云效单页响应过大，请减小分页大小");return response;}
                if((code==429||code>=500)&&attempt<2) {
                    long delay=Math.min(5,Math.max(1,longValue(response.headers().firstValue("Retry-After").orElse("0"))));Thread.sleep(Math.max(delay*1000,500L*(1L<<attempt)));continue;
                }
                if(code==401||code==403) throw new Problem(502,"云效认证失败或权限不足（HTTP "+code+"），请检查令牌及项目只读权限");
                if(code==404) throw new Problem(502,"YUNXIAO_NOT_FOUND","云效接口未找到（HTTP 404），请核对服务接入点、组织管理后台的组织标识，以及令牌对该组织的访问权限");
                throw new Problem(502,"云效请求失败（HTTP "+code+"）");
            } catch(Problem e) {throw e;} catch(InterruptedException e) {Thread.currentThread().interrupt();throw new Problem(503,"同步已中断");}
            catch(Exception e) {if(attempt==2) throw new Problem(502,"云效网络连接失败或响应无效，请检查服务接入点");}
        }
        throw new Problem(502,"云效请求失败");
    }
    private static int integer(String value) {try{return Integer.parseInt(value.trim());}catch(Exception e){return 0;}}
    private static long longValue(String value) {try{return Long.parseLong(value.trim());}catch(Exception e){return 0;}}
}
