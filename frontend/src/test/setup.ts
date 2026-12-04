import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

// findBy*/waitFor give up after 1 s by default. A page test that renders a
// whole route can take longer than that on a slow machine or under coverage
// instrumentation, and then fails without anything being wrong.
configure({ asyncUtilTimeout: 5000 })

afterEach(() => {
  cleanup()
})
