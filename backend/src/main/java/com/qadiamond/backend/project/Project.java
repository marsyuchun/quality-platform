package com.qadiamond.backend.project;

import com.baomidou.mybatisplus.annotation.*;

@TableName("qd_project")
public class Project {
    @TableId(type=IdType.INPUT) public String id;
    public String sourceId;
    public String externalId;
    public String name;
    public String code;
    public String sourceStatus;
    public Long sourceModified;
    public Boolean pipelineEnabled;
    public Boolean available;
    public Long onboardingVersion;
    public Long onboardedAt;
    public Long syncedAt;
}
