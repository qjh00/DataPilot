/**
 * 统一 HTTP 客户端入口。
 * - baseURL 由 Vite dev proxy 处理，生产后续同源托管
 * - 统一 4xx/5xx 错误转成 ApiError 对象
 * - 透传后端 request_id 到前端错误信息（不泄漏堆栈）
 */
import axios from 'axios'

export interface ApiError {
  code: string
  message: string
  details?: Record<string, unknown>
  request_id?: string
  http_status: number
}

export class DataPilotApiError extends Error {
  code: string
  details?: Record<string, unknown>
  request_id?: string
  http_status: number

  constructor(apiError: ApiError) {
    super(apiError.message)
    this.name = 'DataPilotApiError'
    this.code = apiError.code
    this.details = apiError.details
    this.request_id = apiError.request_id
    this.http_status = apiError.http_status
  }
}

/** 会话类 401：应清空登录态并引导重新登录（Q-D120-C A，按 code 区分，不靠路由位置猜） */
const SESSION_ERROR_CODES = new Set([
  'AUTH_REQUIRED',
  'SESSION_INVALID',
  'SESSION_EXPIRED',
  'AUTH_DISABLED',
])
/** 首登未改密访问业务接口：强制跳改密页 */
const PASSWORD_CHANGE_REQUIRED = 'PASSWORD_CHANGE_REQUIRED'

export type AuthErrorHandler = (code: string) => void
let authErrorHandler: AuthErrorHandler | null = null

/** 注册全局认证错误处理器（由 main.ts 在 router 安装前注册）。 */
export function registerAuthErrorHandler(handler: AuthErrorHandler): void {
  authErrorHandler = handler
}

function maybeHandleAuthError(
  err: DataPilotApiError,
  skipAuthHandler = false,
): void {
  if (!authErrorHandler || skipAuthHandler) return
  if (
    (err.http_status === 401 && SESSION_ERROR_CODES.has(err.code)) ||
    (err.http_status === 403 && err.code === PASSWORD_CHANGE_REQUIRED)
  ) {
    authErrorHandler(err.code)
  }
}

declare module 'axios' {
  export interface AxiosRequestConfig {
    /** 仅用于应用启动时的匿名会话恢复；401 静默，不误报“登录过期”。 */
    skipAuthHandler?: boolean
  }
}

export interface Envelope {
  error?: ApiError
  [key: string]: unknown
}

const client = axios.create({
  baseURL: '',
  timeout: 90_000,
  headers: { 'Content-Type': 'application/json' },
})

client.interceptors.response.use(
  (response) => {
    const data = response.data as Envelope
    // FastAPI 自定义 ApiError handler 返回的 envelope（契约恒含 request_id，
    // 见后端 api/errors.py error_payload）。注意：run 状态响应的 error 字段是
    // 失败原因负载（含 suggestion/retried，无 request_id），属合法业务数据，
    // 不能在此拦截，否则失败 run 的状态/错误码永远到不了前端（DP-058d 缺陷修复）。
    const err = data && typeof data === 'object' ? data.error : undefined
    if (err && typeof err === 'object' && 'request_id' in err) {
      const apiErr = new DataPilotApiError({
        code: err.code,
        message: err.message,
        details: err.details,
        request_id: err.request_id,
        http_status: response.status,
      })
      maybeHandleAuthError(apiErr, response.config.skipAuthHandler)
      throw apiErr
    }
    return response
  },
  (error) => {
    if (error.response) {
      const body = error.response.data
      if (body?.error?.code) {
        const apiErr = new DataPilotApiError({
          code: body.error.code,
          message: body.error.message ?? '请求失败',
          details: body.error.details,
          request_id: body.error.request_id,
          http_status: error.response.status,
        })
        maybeHandleAuthError(apiErr, error.config?.skipAuthHandler)
        throw apiErr
      }
      // 非标准错误体（如 FastAPI 默认 {"detail": ...}）：尽量带上原因，不吞信息
      const detail = typeof body?.detail === 'string' ? body.detail : ''
      const hint = error.response.status === 404
        ? '。接口或资源不存在；若刚更新过后端代码，请重启后端服务'
        : ''
      throw new DataPilotApiError({
        code: 'HTTP_ERROR',
        message: `请求失败 (HTTP ${error.response.status})${detail ? `：${detail}` : ''}${hint}`,
        http_status: error.response.status,
      })
    }
    if (error.code === 'ECONNABORTED') {
      throw new DataPilotApiError({
        code: 'REQUEST_TIMEOUT',
        message: '请求等待超时（>90秒），可能是模型响应慢。请稍后重试，或简化问题。',
        http_status: 0,
      })
    }
    throw new DataPilotApiError({
      code: 'NETWORK_ERROR',
      message: '无法连接到后端服务，请确认 DataPilot 后端已启动',
      http_status: 0,
    })
  },
)

export default client
