package com.qadiamond.backend.auth;

import com.qadiamond.backend.core.*;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.beans.factory.annotation.Value;
import java.nio.file.*;
import java.security.SecureRandom;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@Component @Order(0)
public class Bootstrap implements ApplicationRunner {
    private final Db db;private final PasswordEncoder encoder;private final String username,password,runtime;
    public Bootstrap(Db db,PasswordEncoder encoder,@Value("${qa.bootstrap.username}") String username,@Value("${qa.bootstrap.password}") String password,@Value("${qa.runtime-dir}") String runtime) {
        this.db=db;this.encoder=encoder;this.username=username;this.password=password;this.runtime=runtime;
    }
    public static String randomPassword() { byte[] bytes=new byte[18];new SecureRandom().nextBytes(bytes);return "Qd9!"+Base64.getUrlEncoder().withoutPadding().encodeToString(bytes); }
    @Override public void run(ApplicationArguments args) throws Exception {
        if(db.count("SELECT COUNT(*) FROM qd_user")==0) {
            String initial=password.isBlank()?randomPassword():password;
            if(initial.length()<12) throw new IllegalStateException("初始管理员密码至少 12 位");
            String id=id();
            db.update("INSERT INTO qd_user(id,username,display_name,password_hash,role_code,admin_flag,created_at,updated_at) VALUES(?,?,?,?,?,TRUE,?,?)",id,username,"系统管理员",encoder.encode(initial),"DEV",now(),now());
            if(password.isBlank()) {
                Path file=Path.of(runtime,"bootstrap-admin.json");Files.createDirectories(file.getParent());
                // 重建空数据库时保留历史凭证文件，避免覆盖已有文件。
                if(Files.exists(file)) file=Path.of(runtime,"bootstrap-admin-"+now()+".json");
                SecretVault.writePrivate(file,db.json(Map.of("username",username,"password",initial,"instruction","首次登录必须修改密码")));
                org.slf4j.LoggerFactory.getLogger(Bootstrap.class).info("初始管理员凭证已生成到 {}，首次登录需修改密码",file.toAbsolutePath());
            }
        }
        if(db.one("SELECT setting_key FROM qd_setting WHERE setting_key='security-lock'")==null) db.update("INSERT INTO qd_setting VALUES('security-lock','1')");
        for(String[] seed:List.of(new String[]{"discover","项目发现同步","PROJECT"},new String[]{"requirements","需求同步","REQUIREMENT"},new String[]{"relations","关联任务与缺陷同步","RELATION"})) {
            if(db.one("SELECT id FROM qd_job WHERE id=?",seed[0])==null) db.update("INSERT INTO qd_job(id,name,kind,sync_mode,selected_projects,cron_expression,updated_at) VALUES(?,?,?,?,?,?,?)",seed[0],seed[1],seed[2],"INCREMENTAL","[]","0 0 * * * ?",now());
        }
    }
}
