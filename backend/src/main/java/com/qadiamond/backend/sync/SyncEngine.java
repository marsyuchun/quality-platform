package com.qadiamond.backend.sync;

import com.qadiamond.backend.cloud.*;
import com.qadiamond.backend.core.*;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Value;
import tools.jackson.databind.JsonNode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import static com.qadiamond.backend.core.Db.*;

@Service
public class SyncEngine {
    private final Db db;private final SourceService sources;private final CloudClient cloud;private final ExecutionLease leases;private final int maxPages;
    private final ThreadPoolExecutor workers=new ThreadPoolExecutor(2,2,0,TimeUnit.SECONDS,new ArrayBlockingQueue<>(8),r->{Thread t=new Thread(r,"yunxiao-sync");t.setDaemon(true);return t;});
    private final ConcurrentMap<String,BatchControl> batches=new ConcurrentHashMap<>();
    private static class BatchControl {
        final AtomicBoolean stopped=new AtomicBoolean();
        volatile Thread runner;
        void check() {if(stopped.get()) throw new CancellationException("已请求停止本批次执行");}
    }
    public SyncEngine(Db db,SourceService sources,CloudClient cloud,ExecutionLease leases,@Value("${qa.yunxiao.max-pages:10000}") int maxPages) {this.db=db;this.sources=sources;this.cloud=cloud;this.leases=leases;this.maxPages=maxPages;}
    @jakarta.annotation.PreDestroy public void shutdown() {
        workers.shutdown();try {if(!workers.awaitTermination(40,TimeUnit.SECONDS)) workers.shutdownNow();}catch(InterruptedException e){workers.shutdownNow();Thread.currentThread().interrupt();}
    }
    public record Accepted(String batchId,List<String> runIds) { }
    private record Planned(Map<String,Object> job,List<Map<String,Object>> projects,String run) { }
    public Accepted submit(List<Map<String,Object>> jobs,String trigger,String retryOf,Set<String> retryProjects) {
        if(jobs.isEmpty()) throw new Problem(400,"没有可执行的任务");
        CloudClient.Source source=sources.source();long cutoff=now();String batch=id();var planned=new ArrayList<Planned>();
        for(var job:jobs) {
            var projects=db.rows("SELECT * FROM qd_project WHERE source_id=? AND pipeline_enabled=TRUE AND available=TRUE ORDER BY id",source.id());
            if("SELECTED".equals(str(job,"syncMode"))) {Set<String> selected=new HashSet<>(db.strings(str(job,"selectedProjects")));projects=projects.stream().filter(p->selected.contains(str(p,"id"))).toList();}
            if(retryProjects!=null&&!retryProjects.isEmpty()) projects=projects.stream().filter(p->retryProjects.contains(str(p,"id"))).toList();
            String run=id();var config=new LinkedHashMap<>(job);config.put("source",source.snapshot());config.put("cutoff",cutoff);config.put("timezone","Asia/Shanghai");
            db.update("INSERT INTO qd_run(id,batch_id,job_id,source_id,retry_of,trigger_type,status,config_snapshot,scope_snapshot,started_at,message) VALUES(?,?,?,?,?,?,?,?,?,?,?)",run,batch,job.get("id"),source.id(),retryOf,trigger,"QUEUED",db.json(config),db.json(projects.stream().map(p->Map.of("id",p.get("id"),"name",p.get("name"),"onboardingVersion",p.get("onboardingVersion"))).toList()),cutoff,"等待执行");
            planned.add(new Planned(job,projects,run));
        }
        var control=new BatchControl();batches.put(batch,control);
        try { workers.execute(()->{
            control.runner=Thread.currentThread();
            try {execute(source,batch,cutoff,planned,control);}
            catch(CancellationException ignored) { /* 用户停止批次，不作为任务失败。 */ }
            finally {
                if(control.stopped.get()) {Thread.interrupted();completeStoppedBatch(batch);}
                control.runner=null;batches.remove(batch,control);
            }
        }); }
        catch(RejectedExecutionException e) {batches.remove(batch,control);for(var plan:planned) finish(plan.run,"FAILED","执行队列已满，请稍后重试");throw new Problem(429,"执行队列已满，请稍后重试");}
        return new Accepted(batch,planned.stream().map(Planned::run).toList());
    }
    public Map<String,Object> cancel(String runId) {
        var run=db.require("SELECT * FROM qd_run WHERE id=?",runId);String batch=str(run,"batchId");
        if(db.count("SELECT COUNT(*) FROM qd_run WHERE batch_id=? AND status IN ('QUEUED','RUNNING','CANCELLING')",batch)==0) return Map.of("message","该批次已结束","status",run.get("status"));
        var control=batches.get(batch);if(control!=null) control.stopped.set(true);
        db.update("UPDATE qd_run SET status='CANCELLING',message='已请求停止，正在结束当前请求' WHERE batch_id=? AND status IN ('QUEUED','RUNNING')",batch);
        Thread runner=control==null?null:control.runner;
        if(runner!=null) runner.interrupt();else completeStoppedBatch(batch);
        return Map.of("message","已停止或正在停止本批次，后续阶段不再执行","status",db.require("SELECT status FROM qd_run WHERE id=?",runId).get("status"));
    }
    public void recoverStoppedBatches() {
        for(var row:db.rows("SELECT DISTINCT batch_id FROM qd_run WHERE status='CANCELLING'")) completeStoppedBatch(str(row,"batchId"));
    }
    private void completeStoppedBatch(String batch) {
        db.update("UPDATE qd_run_project SET status='CANCELLED',message='执行已手动停止；完整同步进度未提交' WHERE status='RUNNING' AND run_id IN (SELECT id FROM qd_run WHERE batch_id=? AND status IN ('QUEUED','RUNNING','CANCELLING','CANCELLED'))",batch);
        for(var row:db.rows("SELECT id FROM qd_run WHERE batch_id=? AND status IN ('QUEUED','RUNNING','CANCELLING')",batch)) {
            String run=str(row,"id");log(run,null,"INFO","用户已停止本批次执行，后续阶段不再执行，保留上次成功进度");
            finish(run,"CANCELLED","执行已手动停止，保留已同步数据与上次成功进度");
        }
    }
    private void execute(CloudClient.Source source,String batch,long cutoff,List<Planned> plans,BatchControl control) {
        control.check();
        String lock="source:"+source.id(),owner=leases.acquire(lock);
        if(owner==null) {for(var plan:plans) finish(plan.run,"SKIPPED","同一数据源已有任务执行中，本批次跳过");return;}
        var session=new Session(source,lock,owner,cutoff,control);
        try {
            for(var plan:plans) {
                control.check();
                if(db.update("UPDATE qd_run SET status='RUNNING',message='执行中' WHERE id=? AND status='QUEUED'",plan.run)==0) continue;
                try {
                    if("PROJECT".equals(str(plan.job,"kind"))) discover(session,plan);
                    else {
                        if(plan.projects.isEmpty()) log(plan.run,null,"INFO","没有符合范围的接入项目，请先在项目管理中勾选接入");
                        for(var project:plan.projects) syncProject(session,plan,project);
                    }
                    long failed=db.count("SELECT COUNT(*) FROM qd_run_project WHERE run_id=? AND status='FAILED'",plan.run);
                    finish(plan.run,failed>0?"PARTIAL_FAILED":"SUCCESS",failed>0?"部分项目失败，可查看详情并重试失败项目":"执行完成");
                } catch(Exception e) {if(control.stopped.get()) break;String message=message(e);log(plan.run,null,"ERROR",message);finish(plan.run,"FAILED",message);}
            }
        } finally {if(control.stopped.get()) Thread.interrupted();leases.release(lock,owner);}
    }
    private class Session {
        final CloudClient.Source source;final String lock,owner;final long cutoff;final BatchControl control;
        Session(CloudClient.Source source,String lock,String owner,long cutoff,BatchControl control) {this.source=source;this.lock=lock;this.owner=owner;this.cutoff=cutoff;this.control=control;}
        <T> T write(java.util.function.Supplier<T> action) {control.check();return leases.guard(lock,owner,()->{control.check();T value=action.get();control.check();return value;});}
        void pulse() {control.check();write(()->null);if(Thread.currentThread().isInterrupted()) throw new Problem(503,"服务停止，同步中断");}
        void eligible(Map<String,Object> project) {
            var current=db.require("SELECT * FROM qd_project WHERE id=?",project.get("id"));
            if(!bool(current,"pipelineEnabled")||!bool(current,"available")||num(current,"onboardingVersion")!=num(project,"onboardingVersion")) throw new Problem(409,"项目接入范围已改变，本次不提交进度");
        }
    }
    private void discover(Session s,Planned plan) {
        String detail=detail(plan.run,null,"云效项目目录","PAGED_PROJECTS",null,null,s.cutoff,false);int size=(int)num(plan.job,"pageSize"),page=1,steps=0;Set<String> seen=new HashSet<>();
        try {
            do {
                if(++steps>maxPages) throw new Problem(502,"项目分页超过安全上限，未标记缺失项目");s.pulse();var result=cloud.projects(s.source,page,size);int currentPage=page;
                if(page>1&&!result.items().isEmpty()&&result.items().stream().allMatch(item->seen.contains(required(item,"id")))) throw new Problem(502,"云效项目分页未返回新项目，已停止继续请求；目录完整性未确认");
                s.write(()->{
                    for(JsonNode item:result.items()) {
                        String external=required(item,"id"),name=clip(text(item,"name"),255);if(!seen.add(external)) continue;
                        var old=db.one("SELECT * FROM qd_project WHERE source_id=? AND external_id=?",s.source.id(),external);
                        String code=clip(text(item,"customCode"),128),status=clip(text(item.path("status"),"name"),128);long modified=time(item,"gmtModified");
                        String effect;
                        if(old==null) {
                            db.update("INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,source_modified,synced_at) VALUES(?,?,?,?,?,?,?,?)",id(),s.source.id(),external,name,code,status,modified,now());effect="created";
                        } else {
                            effect=name.equals(str(old,"name"))&&code.equals(str(old,"code"))&&status.equals(str(old,"sourceStatus"))&&bool(old,"available")?"unchanged":"updated";
                            db.update("UPDATE qd_project SET name=?,code=?,source_status=?,source_modified=?,available=TRUE,synced_at=? WHERE id=?",name,code,status,modified,now(),old.get("id"));
                        }
                        increment(detail,effect);
                    }
                    db.update("UPDATE qd_run_project SET page_count=page_count+1,last_page=? WHERE id=?",currentPage,detail);return null;
                });
                log(plan.run,null,"INFO","项目目录第 "+page+" 页完成，读取 "+result.items().size()+" 条");page=result.next();
            }while(page>0);
            s.write(()->{
                for(var project:db.rows("SELECT id,external_id FROM qd_project WHERE source_id=?",s.source.id())) if(!seen.contains(str(project,"externalId"))) db.update("UPDATE qd_project SET available=FALSE WHERE id=?",project.get("id"));
                db.update("UPDATE qd_run_project SET status='SUCCESS',message='项目目录已刷新；新增项目默认不接入' WHERE id=?",detail);return null;
            });
        } catch(Exception e) {if(!s.control.stopped.get()) failDetail(detail,message(e));throw e;}
    }
    private void syncProject(Session s,Planned plan,Map<String,Object> project) {
        String kind=str(plan.job,"kind"),projectId=str(project,"id");long version=s.source.version()*1_000_000+num(project,"onboardingVersion");
        var checkpoint=db.one("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type=?",projectId,kind);
        boolean baseline=checkpoint==null||num(checkpoint,"scopeVersion")!=version;
        boolean incremental="INCREMENTAL".equals(str(plan.job,"syncMode"))&&!baseline;
        Long before=checkpoint==null?null:num(checkpoint,"watermark");long start=incremental?Math.max(0,before-300_000):0;
        String strategy=kind.equals("REQUIREMENT")?"PAGED_SCAN_LOCAL_MODIFIED":"ALL_REQUIREMENTS_AND_RELATIONS";
        String detail=detail(plan.run,projectId,str(project,"name"),strategy,before,start,s.cutoff,baseline);
        log(plan.run,projectId,"INFO",baseline?"首次接入或配置变化，建立完整同步基线":"开始"+(incremental?"增量扫描（重叠窗口 5 分钟）":"全量扫描"));
        try {
            s.write(()->{
                s.eligible(project);
                if(kind.equals("RELATION")) requireRequirementBaseline(projectId,version);
                return null;
            });
            if(kind.equals("REQUIREMENT")) {
                // 云效公开接口未承诺按 gmtModified 搜索；分页扫描后在本地按修改时间和内容摘要判断。
                log(plan.run,projectId,"INFO","云效公开搜索接口采用创建时间排序；当前通过分页扫描及本地修改时间比较保证变更覆盖");
                var dedupe=new HashSet<String>();int[] pages={0};scanRequirements(s,plan,project,detail,start,0,s.cutoff,null,0,dedupe,pages);
            } else syncRelations(s,plan,project,detail);
            s.write(()->{
                s.eligible(project);
                if(kind.equals("RELATION")) {
                    requireRequirementBaseline(projectId,version);
                }
                if(db.update("UPDATE qd_checkpoint SET scope_version=?,watermark=? WHERE project_id=? AND data_type=?",version,s.cutoff,projectId,kind)==0) db.update("INSERT INTO qd_checkpoint VALUES(?,?,?,?)",projectId,kind,version,s.cutoff);
                db.update("UPDATE qd_run_project SET status='SUCCESS',watermark_after=?,message='同步完成，进度已提交' WHERE id=?",s.cutoff,detail);return null;
            });
        } catch(Exception e) {if(s.control.stopped.get()) throw new CancellationException("执行已停止");failDetail(detail,message(e));log(plan.run,projectId,"ERROR",message(e)+"；保留上次成功进度");}
    }
    private void requireRequirementBaseline(String projectId,long version) {
        var req=db.one("SELECT * FROM qd_checkpoint WHERE project_id=? AND data_type='REQUIREMENT'",projectId);
        if(req==null||num(req,"scopeVersion")!=version) throw new Problem(409,"需求完整基线尚未完成，请先完成该项目的需求同步，再同步关联任务与缺陷");
    }
    private static final DateTimeFormatter WINDOW=DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.of("Asia/Shanghai"));
    private void scanRequirements(Session s,Planned plan,Map<String,Object> project,String detail,long start,long from,long to,String conditions,int depth,Set<String> dedupe,int[] pages) {
        int size=(int)num(plan.job,"pageSize"),page=1;boolean first=true;
        db.update("UPDATE qd_run_project SET segment_count=segment_count+1 WHERE id=?",detail);
        do {
            if(++pages[0]>maxPages) throw new Problem(502,"分页数量超过上限，进度保持不变");s.pulse();s.eligible(project);
            var result=cloud.requirements(s.source,str(project,"externalId"),page,size,conditions);
            if(first&&result.total()>10000) {
                long fromSeconds=from/1000,toSeconds=to/1000;
                if(depth>=40||toSeconds-fromSeconds<1) throw new Problem(502,"同一创建时间窗口超过云效 10000 条查询限制，请缩小数据范围或申请接口支持");
                long middle=(fromSeconds+toSeconds)/2;
                scanRequirements(s,plan,project,detail,start,fromSeconds*1000,middle*1000,condition(fromSeconds*1000,middle*1000),depth+1,dedupe,pages);
                scanRequirements(s,plan,project,detail,start,(middle+1)*1000,toSeconds*1000,condition((middle+1)*1000,toSeconds*1000),depth+1,dedupe,pages);
                return;
            }
            first=false;int current=page;
            s.write(()->{
                s.eligible(project);
                for(JsonNode item:result.items()) {
                    String external=required(item,"id");if(!dedupe.add(external)) continue;
                    if(!"Req".equals(text(item,"categoryId"))) throw new Problem(502,"云效需求响应包含非需求工作项，已停止该项目");
                    if(!str(project,"externalId").equals(text(item.path("space"),"id"))) throw new Problem(502,"云效工作项所属项目与请求范围不一致");
                    long modified=time(item,"gmtModified");
                    if(modified>s.cutoff) continue;
                    var old=db.one("SELECT * FROM qd_workitem WHERE source_id=? AND external_id=?",s.source.id(),external);
                    if(start>0&&modified>0&&modified<start&&old!=null) increment(detail,"unchanged");
                    else increment(detail,upsert(s.source,project,item));
                }
                db.update("UPDATE qd_run_project SET page_count=page_count+1,last_page=? WHERE id=?",current,detail);return null;
            });
            log(plan.run,str(project,"id"),"INFO","需求分段深度 "+depth+"，第 "+page+" 页完成，读取 "+result.items().size()+" 条");
            if(result.next()>0&&(long)result.next()*result.pageSize()>10000) throw new Problem(502,"云效分页达到 10000 条边界且未提供可靠总数，进度保持不变");
            page=result.next();
        }while(page>0);
    }
    private String condition(long from,long to) {
        return db.json(Map.of("conditionGroups",List.of(List.of(Map.of("fieldIdentifier","gmtCreate","operator","BETWEEN","value",List.of(WINDOW.format(Instant.ofEpochMilli(from))),"toValue",WINDOW.format(Instant.ofEpochMilli(to)),"className","date","format","input")))));
    }
    private void syncRelations(Session s,Planned plan,Map<String,Object> project,String detail) {
        String after="";int page=0;var cache=new LinkedHashMap<String,JsonNode>(256,0.75f,true) { @Override protected boolean removeEldestEntry(Map.Entry<String,JsonNode> e) {return size()>1000;} };
        while(true) {
            var requirements=db.rows("SELECT * FROM qd_workitem WHERE project_id=? AND category='Req' AND id>? ORDER BY id LIMIT ?",project.get("id"),after,num(plan.job,"pageSize"));
            if(requirements.isEmpty()) break;if(++page>maxPages) throw new Problem(502,"关联分页超过安全上限");
            for(var req:requirements) {
                s.pulse();s.eligible(project);var targets=new LinkedHashMap<String,JsonNode>();var links=new LinkedHashMap<String,String>();
                var recordCounts=new LinkedHashMap<String,Integer>();int ignored=0;
                try {
                    for(String type:List.of("PARENT","SUB","ASSOCIATED")) {
                        s.pulse();
                        var records=cloud.relations(s.source,str(req,"externalId"),type);
                        recordCounts.put(type,records.size());
                        for(JsonNode relation:records) {
                            // 文档示例为 WORKITEM；中心版实际也直接返回 Task / Bug，最终类别以目标详情为准。
                            String resourceType=required(relation,"resourceType").toUpperCase(Locale.ROOT);
                            if(!Set.of("WORKITEM","TASK","BUG").contains(resourceType)) {ignored++;continue;}
                            String target=required(relation,"resourceId");JsonNode item=cache.get(target);
                            if(item==null) {s.pulse();item=cloud.workitem(s.source,target);cache.put(target,item);}
                            if(!target.equals(text(item,"id"))) throw new Problem(502,"云效关联目标标识不一致");
                            if(!Set.of("Task","Bug").contains(required(item,"categoryId"))) {ignored++;continue;}
                            targets.put(target,item);links.put(target+"|"+type,type);
                        }
                    }
                    s.write(()->{
                        s.eligible(project);var ids=new HashMap<String,String>();long tasks=0,bugs=0;
                        for(var entry:targets.entrySet()) {
                            var targetProject=db.one("SELECT * FROM qd_project WHERE source_id=? AND external_id=?",s.source.id(),required(entry.getValue().path("space"),"id"));
                            if(targetProject==null) throw new Problem(502,"关联目标所属项目尚未发现，请先执行项目发现");
                            increment(detail,upsert(s.source,targetProject,entry.getValue()));
                            ids.put(entry.getKey(),str(db.require("SELECT id FROM qd_workitem WHERE source_id=? AND external_id=?",s.source.id(),entry.getKey()),"id"));
                            if("Task".equals(text(entry.getValue(),"categoryId"))) tasks++;else bugs++;
                        }
                        db.update("DELETE FROM qd_relation WHERE requirement_id=?",req.get("id"));
                        for(var entry:links.entrySet()) {String external=entry.getKey().substring(0,entry.getKey().lastIndexOf('|'));db.update("INSERT INTO qd_relation VALUES(?,?,?,?)",req.get("id"),ids.get(external),entry.getValue(),now());}
                        db.update("UPDATE qd_workitem SET relations_synced_at=?,relations_stale=FALSE WHERE id=?",now(),req.get("id"));
                        db.update("UPDATE qd_run_project SET task_count=task_count+?,bug_count=bug_count+?,relation_count=relation_count+? WHERE id=?",tasks,bugs,links.size(),detail);return null;
                    });
                    long tasks=targets.values().stream().filter(item->"Task".equals(text(item,"categoryId"))).count();
                    String label=str(req,"serialNumber");if(label.isBlank()) label=str(req,"externalId");
                    log(plan.run,str(project,"id"),"INFO","需求 "+label+"：父项 "+recordCounts.get("PARENT")+"、子项 "+recordCounts.get("SUB")+"、关联项 "+recordCounts.get("ASSOCIATED")+"；同步任务 "+tasks+"、缺陷 "+(targets.size()-tasks)+"、关系 "+links.size()+"；忽略其他资源 "+ignored);
                } catch(Exception e) {db.update("UPDATE qd_workitem SET relations_stale=TRUE WHERE id=?",req.get("id"));throw e;}
                after=str(req,"id");
            }
            db.update("UPDATE qd_run_project SET page_count=page_count+1,last_page=? WHERE id=?",page,detail);
            log(plan.run,str(project,"id"),"INFO","关联扫描第 "+page+" 页完成，检查 "+requirements.size()+" 个需求（包括未修改的需求）");
        }
    }
    private String upsert(CloudClient.Source source,Map<String,Object> project,JsonNode item) {
        String external=required(item,"id"),category=required(item,"categoryId"),subject=clip(text(item,"subject"),1024),serial=clip(text(item,"serialNumber"),128),status=clip(text(item.path("status"),"displayName"),128),owner=clip(text(item.path("assignedTo"),"name"),255);
        if(status.isEmpty()) status=clip(text(item.path("status"),"name"),128);
        long modified=time(item,"gmtModified");String hash=hash(db.json(List.of(project.get("id"),category,subject,serial,status,owner,modified)));
        var old=db.one("SELECT * FROM qd_workitem WHERE source_id=? AND external_id=?",source.id(),external);
        if(old==null) {
            db.update("INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,subject,source_status,owner_name,source_modified,content_hash,synced_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",id(),source.id(),project.get("id"),external,category,serial,subject,status,owner,modified,hash,now());return "created";
        }
        if(num(old,"sourceModified")>modified&&modified>0) return "unchanged";
        if(hash.equals(str(old,"contentHash"))) {db.update("UPDATE qd_workitem SET synced_at=? WHERE id=?",now(),old.get("id"));return "unchanged";}
        db.update("UPDATE qd_workitem SET project_id=?,category=?,serial_number=?,subject=?,source_status=?,owner_name=?,source_modified=?,content_hash=?,synced_at=? WHERE id=?",project.get("id"),category,serial,subject,status,owner,modified,hash,now(),old.get("id"));return "updated";
    }
    private void increment(String detail,String column) {
        String field=switch(column){case "created"->"created_count";case "updated"->"updated_count";default->"unchanged_count";};
        db.update("UPDATE qd_run_project SET read_count=read_count+1,"+field+"="+field+"+1 WHERE id=?",detail);
    }
    private String detail(String run,String project,String name,String strategy,Long before,Long start,long end,boolean baseline) {
        String id=id();db.update("INSERT INTO qd_run_project(id,run_id,project_id,project_name,status,watermark_before,window_start,window_end,baseline,strategy,message) VALUES(?,?,?,?,?,?,?,?,?,?,?)",id,run,project,name,"RUNNING",before,start,end,baseline,strategy,"执行中");return id;
    }
    private void failDetail(String id,String message) {db.update("UPDATE qd_run_project SET status='FAILED',failed_count=failed_count+1,message=? WHERE id=?",clip(message,1024),id);}
    private void finish(String run,String status,String message) {
        var sum=db.require("SELECT COALESCE(SUM(read_count),0) AS metric_read,COALESCE(SUM(created_count),0) AS metric_created,COALESCE(SUM(updated_count),0) AS metric_updated,COALESCE(SUM(unchanged_count),0) AS metric_unchanged,COALESCE(SUM(failed_count),0) AS metric_failed FROM qd_run_project WHERE run_id=?",run);
        db.update("UPDATE qd_run SET status=?,ended_at=?,message=?,read_count=?,created_count=?,updated_count=?,unchanged_count=?,failed_count=?,skipped_count=? WHERE id=?"+(status.equals("CANCELLED")?"":" AND status NOT IN ('CANCELLING','CANCELLED')"),status,now(),clip(message,1024),sum.get("metricRead"),sum.get("metricCreated"),sum.get("metricUpdated"),sum.get("metricUnchanged"),Math.max(num(sum,"metricFailed"),status.equals("FAILED")?1:0),status.equals("SKIPPED")?1:0,run);
    }
    private void log(String run,String project,String level,String message) {db.update("INSERT INTO qd_run_log VALUES(?,?,?,?,?,?)",id(),run,project,now(),level,clip(message,1024));}
    public static String message(Exception e) {return e instanceof Problem?e.getMessage():"同步处理失败（"+e.getClass().getSimpleName()+"），本项目进度保持不变";}
    private static String text(JsonNode node,String field) {return node.path(field).asString("");}
    private static String required(JsonNode node,String field) {String value=text(node,field);if(value.isBlank()||value.length()>128) throw new Problem(502,"云效响应缺少有效的 "+field);return value;}
    private static long time(JsonNode node,String field) {try{return Long.parseLong(text(node,field));}catch(Exception e){return 0;}}
    private static String clip(String text,int size) {return text.length()>size?text.substring(0,size):text;}
    private static String hash(String text) {try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));}catch(Exception e){throw new IllegalStateException(e);}}
}
