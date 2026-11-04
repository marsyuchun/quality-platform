package com.qadiamond.backend.sync;

import org.springframework.context.annotation.*;
import org.springframework.boot.quartz.autoconfigure.SchedulerFactoryBeanCustomizer;

@Configuration
public class SchedulerStartup {
    @Bean SchedulerFactoryBeanCustomizer delayedSchedulerStart() {
        // 等待种子数据、运行恢复和计划校验完成后，才允许 Quartz 触发业务。
        return factory -> factory.setAutoStartup(false);
    }
}
