import { SiteFooter, footerLinkClass } from 'recipes-web'

// The pages pass a react-router <Link>; a plain <a> here, as a preview's own react-router would
// not be the one RecipesRouter provides.
export const AllRecipesLink = () => (
  <SiteFooter
    link={
      <a href="/recipes/" className={footerLinkClass}>
        All Recipes
      </a>
    }
  />
)
export const JoinLink = () => (
  <SiteFooter
    link={
      <a href="/recipes/join" className={footerLinkClass}>
        Publish your own Recipes
      </a>
    }
  />
)
