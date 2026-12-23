import beebotIcon from '@/assets/brand/beebot-icon.png'
import { cn } from '@/lib/utils'

// Brand badge: the bee.bot mascot in the app-icon squircle. The PNG carries the
// rounded shape and transparent corners, so no tile/rounding classes here; size
// via className (default size-14).
export function BrandMark({ className, ...props }: React.ComponentProps<'span'>) {
  return (
    <span className={cn('inline-flex size-14 shrink-0 items-center justify-center', className)} {...props}>
      <img alt="" className="size-full object-contain" src={beebotIcon} />
    </span>
  )
}
