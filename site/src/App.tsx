const projects = [{ name: 'Sift & Serve', href: '/recipes' }]

export default function App() {
  return (
    <main>
      <h1>Hi! I'm Nishant.</h1>
      <p>Here are some of my projects:</p>
      <ul>
        {projects.map((p) => (
          <li key={p.href}>
            <a href={p.href}>{p.name}</a>
          </li>
        ))}
      </ul>
    </main>
  )
}
