package com.qadiamond.backend.sync;

import com.qadiamond.backend.core.*;
import org.springframework.stereotype.Service;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.ApplicationArguments;
import org.springframework.core.annotation.Order;
import org.quartz.*;
import org.springframework.scheduling.quartz.QuartzJobBean;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import java.util.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import static com.qadiamond.backend.core.Db.*;

@Service @Order(10)
public class JobService implements ApplicationRunner {
    private final Db db;private final Scheduler scheduler;private final SyncEngine engine;
    @Value("${spring.quartz.auto-startup:true}") private boolean startAutomatically;
    public JobService(Db db,Scheduler scheduler,SyncEngine engine) {this.db=db;this.scheduler=scheduler;this.engine=engine;}
    @Override public void run(ApplicationArguments args) throws Exception {
        engine.recoverStoppedBatches();
        // 当前部署模型为单实例。上次未结束的批次保留明细并标记中断，不能冒充成功。
        db.update("UPDATE qd_run_project SET status='FAILED',failed_count=failed_count+1,message='服务重启导致执行中断；保留上次成功进度' WHERE status='RUNNING'");
        db.update("UPDATE qd_run SET status='INTERRUPTED',ended_at=?,message='服务重启导致执行中断，可重试' WHERE status IN ('QUEUED','RUNNING')",now());
        db.update("UPDATE qd_execution_lock SET expires_at=0");refreshSchedules();
        if(startAutomatically) scheduler.start();
    }
    public List<Map<String,Object>> orderedEnabled(String cron) {
        return db.rows("SELECT * FROM qd_job WHERE enabled=TRUE"+(cron==null?"":" AND cron_expression=?")+" ORDER BY CASE kind WHEN 'PROJECT' THEN 1 WHEN 'REQUIREMENT' THEN 2 ELSE 3 END",cron==null?new Object[]{}:new Object[]{cron});
    }
    public static List<Long> preview(String expression) {
        try {
            if(expression==null||expression.trim().split("\\s+").length!=6) throw new Problem(400,"请填写 Quartz 六字段 Cron 表达式（秒 分 时 日 月 周）");
            CronExpression cron=new CronExpression(expression.trim());cron.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));
            List<Long> values=new ArrayList<>();Date next=new Date();for(int i=0;i<5;i++){next=cron.getNextValidTimeAfter(next);if(next==null) break;values.add(next.getTime());}
            if(values.isEmpty()) throw new Problem(400,"Cron 表达式没有未来执行时间");return values;
        }catch(Problem e){throw e;}catch(Exception e){throw new Problem(400,"Cron 表达式无效，请使用 Quartz 六字段格式");}
    }
    public synchronized void refreshSchedules() throws SchedulerException {
        Set<JobKey> desired=new HashSet<>();
        for(var row:db.rows("SELECT DISTINCT cron_expression FROM qd_job WHERE enabled=TRUE")) {
            String cron=str(row,"cronExpression"),name=key(cron);JobKey jobKey=new JobKey(name,"qd-sync");desired.add(jobKey);
            if(!scheduler.checkExists(jobKey)) {
                var job=JobBuilder.newJob(DispatchJob.class).withIdentity(jobKey).usingJobData("cron",cron).build();
                var trigger=TriggerBuilder.newTrigger().withIdentity(name,"qd-sync").forJob(jobKey).withSchedule(CronScheduleBuilder.cronSchedule(cron).inTimeZone(TimeZone.getTimeZone("Asia/Shanghai")).withMisfireHandlingInstructionFireAndProceed()).build();
                scheduler.scheduleJob(job,trigger);
            }
        }
        for(JobKey key:scheduler.getJobKeys(org.quartz.impl.matchers.GroupMatcher.jobGroupEquals("qd-sync"))) if(!desired.contains(key)) scheduler.deleteJob(key);
    }
    private String key(String value) {try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))).substring(0,24);}catch(Exception e){throw new IllegalStateException(e);}}
    public void scheduled(String cron) {
        if(db.one("SELECT setting_key FROM qd_setting WHERE setting_key='active-source'")==null) return;
        engine.submit(orderedEnabled(cron),"SCHEDULED",null,null);
    }
    @DisallowConcurrentExecution
    public static class DispatchJob extends QuartzJobBean {
        @Autowired private JobService service;
        @Override protected void executeInternal(JobExecutionContext context) throws JobExecutionException {
            try {service.scheduled(context.getMergedJobDataMap().getString("cron"));}
            catch(Exception e) {throw new JobExecutionException("云效调度提交失败，请查看任务执行详情",false);}
        }
    }
}
