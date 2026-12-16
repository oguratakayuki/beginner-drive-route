/**
 * ストリートビュー（Google マップ）を新しいタブで開くリンク（#33）。URL は streetview.ts で作る。
 * 案内リスト・交差点で止まったときのカード・地図の要注意ポイントのポップアップで使う。
 */
export function StreetViewLink({ url }: { url: string | undefined }) {
  if (!url) return null
  return (
    <a
      className="streetview-link"
      href={url}
      // 新しいタブで開く。noreferrer：開いた先にこのページの URL を渡さず、開いた先からこのページも操作させない
      target="_blank"
      rel="noreferrer"
      title="写真は撮影した時点のもので、今の様子と違うことがあります"
    >
      ストリートビューで見る ↗
    </a>
  )
}
