import { useEffect, useState } from 'react'

export function useFinxRequest(loader, ...parameters) {
  const key = JSON.stringify(parameters)
  const [result, setResult] = useState(null)
  useEffect(() => {
    let current = true
    Promise.resolve().then(() => loader(...JSON.parse(key))).then(
      (data) => { if (current) setResult({ key, data }) },
      (error) => { if (current) setResult({ key, error: error.message }) },
    )
    return () => { current = false }
  }, [key, loader])
  return result?.key === key ? result : { loading: true }
}
