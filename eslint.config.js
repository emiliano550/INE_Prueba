import js from '@eslint/js';
import globals from 'globals';

export default [
  js.configs.recommended,
  {
    files: ['web/**/*.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: { ...globals.browser, maplibregl: 'readonly', Chart: 'readonly' },
    },
    rules: {
      'no-unused-vars': 'error',
      'no-implicit-globals': 'off',
      eqeqeq: 'error',
      'no-restricted-properties': ['error',
        { property: 'innerHTML', message: 'Usa textContent / setDOMContent.' }],
    },
  },
];
