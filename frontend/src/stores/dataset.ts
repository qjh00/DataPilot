/**
 * 数据集 store：列表、当前选中、上传会话。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  listDatasets,
  getDataset,
  getDatasetPreview,
  type DatasetSummary,
  type DatasetDetail,
  type DatasetPreview,
} from '../api/datasets'

export const useDatasetStore = defineStore('dataset', () => {
  const datasets = ref<DatasetSummary[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  const currentDatasetId = ref<string | null>(null)
  const currentDetail = ref<DatasetDetail | null>(null)
  const currentPreview = ref<DatasetPreview | null>(null)

  async function loadDatasets() {
    loading.value = true
    error.value = null
    try {
      datasets.value = await listDatasets()
    } catch (e) {
      error.value = (e as Error).message
    } finally {
      loading.value = false
    }
  }

  async function selectDataset(datasetId: string) {
    loading.value = true
    error.value = null
    try {
      currentDatasetId.value = datasetId
      const [detail, preview] = await Promise.all([
        getDataset(datasetId),
        getDatasetPreview(datasetId),
      ])
      currentDetail.value = detail
      currentPreview.value = preview
      return true
    } catch (e) {
      error.value = (e as Error).message
      currentDatasetId.value = null
      currentDetail.value = null
      currentPreview.value = null
      return false
    } finally {
      loading.value = false
    }
  }

  function clearCurrent() {
    currentDatasetId.value = null
    currentDetail.value = null
    currentPreview.value = null
  }

  return {
    datasets,
    loading,
    error,
    currentDatasetId,
    currentDetail,
    currentPreview,
    loadDatasets,
    selectDataset,
    clearCurrent,
  }
})
