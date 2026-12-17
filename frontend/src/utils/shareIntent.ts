/** UI10 FR-8：一次性共享深链的纯决策函数。 */
export function shouldConsumeShareIntent(input: {
  share: unknown
  detailReady: boolean
  canManage: boolean
  consumed: boolean
}): boolean {
  return !input.consumed
    && input.share === '1'
    && input.detailReady
    && input.canManage
}
