import { PhotoStepView } from 'recipes-web'
import { PHOTO, noop } from '../samples'

const props = { title: 'Pão de Queijo', uploading: false, error: '', onChoose: noop }
export const WithPhoto = () => <PhotoStepView {...props} editable photo={PHOTO} />
export const NoPhoto = () => <PhotoStepView {...props} editable photo={null} />
export const Uploading = () => <PhotoStepView {...props} editable photo={PHOTO} uploading />
export const Live = () => <PhotoStepView {...props} editable={false} photo={PHOTO} />
export const Loading = () => <PhotoStepView {...props} editable photo={undefined} />
export const Failed = () => (
  <PhotoStepView {...props} editable photo={PHOTO} error="That file is over 20 MB. Choose a smaller photo." />
)
