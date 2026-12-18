import { Link } from 'react-router-dom';
import { ExternalLink } from './AtlasDetail';
import { knowledgeById, knowledgePath, nodePath, readingTarget, type ProductFeature } from './knowledge';
import { SourceDate } from './SourceDate';

export function FeatureHistory({ features, articleId }: { features: ProductFeature[]; articleId: string }) {
    return <section className="atlas-study-chapter" aria-label="功能发展史" data-testid="feature-history">
        <h2>功能发展史</h2>
        <nav aria-label="功能发展史目录" className="atlas-research-links">
            {features.map(feature => <Link key={feature.id} to={readingTarget(articleId, 'feature', feature.id)}>{feature.title}</Link>)}
        </nav>
        {features.map(feature => <section key={feature.id} id={'feature-' + feature.id} className="atlas-study-chapter">
            <h3>{feature.title}</h3>
            <p>{feature.summary}</p>
            <ol className="feature-timeline">
                {feature.events.map(event => <li key={event.node}>
                    <span><SourceDate date={event.time} /></span>
                    <h4><Link to={nodePath('product', event.node)}>{event.title}</Link></h4>
                    <p>{event.description}</p>
                    {event.scope && <p className="atlas-reading-meta">{event.scope}</p>}
                    <ExternalLink url={event.url}>原始发布记录</ExternalLink>
                </li>)}
            </ol>
            <div className="atlas-research-links">{feature.links.map(id => {
                const article = knowledgeById.get(id);
                return article && <Link key={id} to={knowledgePath(id)}>{article.title}</Link>;
            })}</div>
        </section>)}
    </section>;
}
