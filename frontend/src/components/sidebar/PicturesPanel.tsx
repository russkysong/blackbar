import { api } from '../../api/client'
import { useStore } from '../../state/store'
import { regionFor } from '../../lib/regions'

/** Every picture in the file, each with a one-click whole-picture redaction. */
export function PicturesPanel() {
  const docId = useStore((s) => s.docId)
  const images = useStore((s) => s.images)
  const proposals = useStore((s) => s.proposals)
  const addRegion = useStore((s) => s.addRegion)
  const removeProposal = useStore((s) => s.removeProposal)
  const scrollToPage = useStore((s) => s.scrollToPage)
  if (!docId || images.length === 0) return null
  const done = images.filter((im) => regionFor(im, proposals)).length
  return (
    <details className="watchlist pictures">
      <summary>
        Pictures <span className="category-count">{done ? `${done}/${images.length}` : images.length}</span>
      </summary>
      <ul className="picture-list">
        {images.map((im) => {
          const region = regionFor(im, proposals)
          const name = im.part ? im.part.split('/').pop() : `Page ${(im.page ?? 0) + 1}`
          return (
            <li key={im.index} className={`picture-item${region ? ' redacted' : ''}`}>
              {im.part ? (
                <img className="picture-thumb" src={api.imageFileUrl(docId, im.index)} alt="" />
              ) : (
                <button className="picture-thumb picture-goto" onClick={() => scrollToPage(im.page ?? 0)} title="Show on the page">
                  p.{(im.page ?? 0) + 1}
                </button>
              )}
              <span className="picture-name" title={im.part ?? undefined}>{name}</span>
              {region ? (
                <button className="mini" onClick={() => removeProposal(region.id)} title="Keep this picture">
                  Undo
                </button>
              ) : (
                <button className="mini" onClick={() => addRegion({ scope: 'image', image: im.index })} title="Destroy every pixel of this picture">
                  Redact picture
                </button>
              )}
            </li>
          )
        })}
      </ul>
    </details>
  )
}
