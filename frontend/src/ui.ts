import type { App } from 'vue'
export { ElMessage } from 'element-plus'
import { ElConfigProvider, ElMenu, ElMenuItem, ElSubMenu, ElButton, ElInput, ElForm, ElFormItem, ElSelect, ElOption, ElDatePicker, ElTag, ElTable, ElTableColumn, ElPagination, ElDialog, ElCheckbox, ElCheckboxGroup, ElSwitch, ElInputNumber, ElRadioGroup, ElRadioButton, ElAlert, ElEmpty, ElDescriptions, ElDescriptionsItem, ElTooltip, ElLoading } from 'element-plus'

export function installUi(app: App) {
  const components = { ElConfigProvider, ElMenu, ElMenuItem, ElSubMenu, ElButton, ElInput, ElForm, ElFormItem, ElSelect, ElOption, ElDatePicker, ElTag, ElTable, ElTableColumn, ElPagination, ElDialog, ElCheckbox, ElCheckboxGroup, ElSwitch, ElInputNumber, ElRadioGroup, ElRadioButton, ElAlert, ElEmpty, ElDescriptions, ElDescriptionsItem, ElTooltip }
  Object.entries(components).forEach(([name, component]) => app.component(name, component))
  app.use(ElLoading)
}
