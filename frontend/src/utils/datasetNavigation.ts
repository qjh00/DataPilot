export type DatasetDetailTab = 'data' | 'fields' | 'relations'

/**
 * 详情页 tab 白名单。关联声明只对业务数据集开放；
 * 数据字典、汇总表以及非法 query 均安全回退到数据预览。
 */
export function normalizeDatasetTab(
  value: unknown,
  relationsSupported: boolean,
): DatasetDetailTab {
  if (value === 'fields') return 'fields'
  if (value === 'relations' && relationsSupported) return 'relations'
  return 'data'
}
