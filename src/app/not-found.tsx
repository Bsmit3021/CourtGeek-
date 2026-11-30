import { AppShell } from '@/components/shell/AppShell'
import NotFound from './(app)/not-found'

export const metadata = { title: 'Page not found' }

/** An address that matches no route gets the same shell and message as an unknown game or team. */
export default function RootNotFound() {
  return (
    <AppShell>
      <NotFound />
    </AppShell>
  )
}
