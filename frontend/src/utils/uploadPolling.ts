export const MAX_UPLOAD_POLL_FAILURES = 5

export type UploadPollFailureDecision =
  | { action: 'retry'; failureCount: number; delayMs: number }
  | { action: 'stop'; failureCount: number; delayMs: null }

/** 第 1～4 次失败分别等待 0.8/1.6/3.2/6.4 秒；第 5 次停止并保留上传会话。 */
export function nextUploadPollFailure(
  previousFailureCount: number,
): UploadPollFailureDecision {
  const failureCount = previousFailureCount + 1
  if (failureCount >= MAX_UPLOAD_POLL_FAILURES) {
    return { action: 'stop', failureCount, delayMs: null }
  }
  return {
    action: 'retry',
    failureCount,
    delayMs: 800 * 2 ** (failureCount - 1),
  }
}
