import { useStore } from '../../state/store'
import { pageRegionFor, regionFor } from '../../lib/regions'

/**
 * Hover actions on one PDF page: redact the whole page, or one whole picture.
 * The server computes the rectangles from the file; these buttons only ask.
 */
export function RegionActions({ pageNo, scale }: { pageNo: number; scale: number }) {
  const kind = useStore((s) => s.meta?.kind)
  const images = useStore((s) => s.images)
  const proposals = useStore((s) => s.proposals)
  const addRegion = useStore((s) => s.addRegion)
  if (kind !== 'pdf') return null
  const pageDone = pageRegionFor(pageNo, proposals)
  const pageImages = images.filter((im) => im.page === pageNo)
  const stop = (e: React.MouseEvent) => e.stopPropagation()
  return (
    <div className="region-actions">
      {!pageDone && (
        <button
          className="region-btn region-btn-page"
          onMouseDown={stop}
          onClick={() => addRegion({ scope: 'page', page: pageNo })}
          title="Remove everything on this page and black it out"
        >
          Redact page
        </button>
      )}
      {!pageDone && pageImages.map((im) => regionFor(im, proposals) ? null : (
        <button
          key={im.index}
          className="region-btn region-btn-image"
          style={{ left: (im.x1 ?? 0) * scale, top: (im.y0 ?? 0) * scale }}
          onMouseDown={stop}
          onClick={() => addRegion({ scope: 'image', image: im.index })}
          title="Destroy every pixel of this picture"
        >
          Redact picture
        </button>
      ))}
    </div>
  )
}
