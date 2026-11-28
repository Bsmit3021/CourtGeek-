const nextJest = require('next/jest')
const createJestConfig = nextJest({ dir: './' })

module.exports = createJestConfig({
  roots: ['<rootDir>/src'],
  testEnvironment: 'jest-environment-jsdom',
  setupFilesAfterEnv: ['<rootDir>/jest.setup.js'],
  moduleNameMapper: {
    '^@/(.*)$': '<rootDir>/src/$1',
    // jsdom resolves @vercel/analytics at its `browser`/`import` condition, which
    // is ESM, and jest's default transform never touches `.mjs` — so importing
    // the root layout (branding.test.tsx reads its `metadata`) died on
    // `Cannot use import statement outside a module`. Point at the package's own
    // CommonJS build: the real module, not a stub, and the same code the
    // `require` condition would give a Node consumer.
    '^@vercel/analytics/next$': '<rootDir>/node_modules/@vercel/analytics/dist/next/index.js',
  },
  modulePathIgnorePatterns: ['<rootDir>/.next/'],
  testPathIgnorePatterns: ['<rootDir>/node_modules/', '<rootDir>/.next/'],
})
