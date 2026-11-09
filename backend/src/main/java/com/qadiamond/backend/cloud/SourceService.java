package com.qadiamond.backend.cloud;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.*;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.annotation.*;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@Service
public class SourceService {
    private final Db db;private final SecretVault vault;private final CloudClient client;
    public SourceService(Db db,SecretVault vault,CloudClient client) {this.db=db;this.vault=vault;this.client=client;}
    public Map<String,Object> active() { return db.one("SELECT s.* FROM qd_source s JOIN qd_setting t ON t.setting_key='active-source' AND s.id=t.setting_value"); }
    public CloudClient.Source source() {
        var row=active();if(row==null) throw new Problem(400,"请先在云效读取连接器中保存令牌与服务接入点");
        return new CloudClient.Source(str(row,"id"),str(row,"edition"),str(row,"baseUrl"),str(row,"organizationId"),num(row,"configVersion"),vault.decrypt(str(row,"credentialCipher")));
    }
    public Map<String,Object> publicConfig() {
        var row=active();if(row==null) return Map.of("configured",false,"tokenConfigured",false,"edition","CENTRAL","baseUrl",CloudClient.CENTRAL_ENDPOINT,"organizationId","","verified",false);
        var result=new LinkedHashMap<String,Object>();for(String key:List.of("id","edition","baseUrl","organizationId","configVersion","verified","verifiedAt")) result.put(key,row.get(key));
        result.put("configured",true);result.put("tokenConfigured",true);return result;
    }
    public record Input(@NotBlank String edition,@NotBlank @Size(max=512) String baseUrl,@Size(max=128) String organizationId,@Size(max=4096) String token) { }
    public synchronized void save(Input input) {
        if(!Set.of("CENTRAL","REGION").contains(input.edition())) throw new Problem(400,"云效版本无效");
        String base=client.endpoint(input.edition(),input.baseUrl()),org=input.organizationId()==null?"":input.organizationId().trim();
        if(input.edition().equals("CENTRAL")&&!org.matches("[A-Za-z0-9_-]{1,128}")) throw new Problem(400,"中心版需要填写组织 ID");
        if(input.edition().equals("REGION")) org="";
        var existing=db.one("SELECT * FROM qd_source WHERE edition=? AND base_url=? AND organization_id=?",input.edition(),base,org);
        var current=active();
        // 仅修正同一中心版组织到官方接入点时，允许沿用当前加密令牌；禁止将令牌迁往其他组织或自定义域名。
        boolean correctingCentral=current!=null&&input.edition().equals("CENTRAL")&&str(current,"edition").equals("CENTRAL")
            &&org.equals(str(current,"organizationId"))&&base.equals(CloudClient.CENTRAL_ENDPOINT)&&!base.equals(str(current,"baseUrl"));
        String token=input.token()==null?"":input.token().trim();
        if(token.isBlank()&&existing==null&&!correctingCentral) throw new Problem(400,"首次配置此数据源需要填写令牌");
        if(token.contains("\n")||token.contains("\r")) throw new Problem(400,"令牌格式无效");
        String id=existing==null?id():str(existing,"id"),organization=org;
        String cipher=!token.isBlank()?vault.encrypt(token):correctingCentral?str(current,"credentialCipher"):str(existing,"credentialCipher");
        db.tx(()->{
            if(existing==null) db.update("INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at) VALUES(?,?,?,?,?,?)",id,input.edition(),base,organization,cipher,now());
            else if(!token.isBlank()||correctingCentral) db.update("UPDATE qd_source SET credential_cipher=?,config_version=config_version+1,verified=FALSE,verified_at=NULL WHERE id=?",cipher,id);
            if(db.update("UPDATE qd_setting SET setting_value=? WHERE setting_key='active-source'",id)==0) db.update("INSERT INTO qd_setting VALUES('active-source',?)",id);
        });
    }
    public Map<String,Object> verify() {
        var source=source();var page=client.projects(source,1,1);
        db.update("UPDATE qd_source SET verified=TRUE,verified_at=? WHERE id=? AND config_version=?",now(),source.id(),source.version());
        return Map.of("message","连接成功，令牌具备项目读取权限","visibleProjects",page.total(),"sampleCount",page.items().size());
    }

    @RestController @RequestMapping("/api/source")
    public static class Controller {
        private final SourceService service;private final Access access;private final Db db;
        public Controller(SourceService service,Access access,Db db) {this.service=service;this.access=access;this.db=db;}
        @GetMapping public Map<String,Object> config() {access.admin();return service.publicConfig();}
        @PutMapping public Map<String,Object> save(@Valid @RequestBody Input input) {access.admin();service.save(input);db.audit(access.identity().id(),"SAVE_SOURCE","active-source");return service.publicConfig();}
        @PostMapping("/verify") public Map<String,Object> verify() {access.admin();return service.verify();}
    }
}
