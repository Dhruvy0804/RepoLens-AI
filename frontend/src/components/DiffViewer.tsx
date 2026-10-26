import ReactDiffViewer, { DiffMethod } from 'react-diff-viewer-continued'

interface DiffViewerProps {
  oldCode: string
  newCode: string
  oldTitle?: string
  newTitle?: string
}

export default function DiffViewer({
  oldCode,
  newCode,
  oldTitle = 'Current (buggy)',
  newTitle = 'Proposed fix',
}: DiffViewerProps) {
  return (
    <div className="rounded-lg overflow-hidden border border-slate-200 text-xs font-mono">
      <ReactDiffViewer
        oldValue={oldCode}
        newValue={newCode}
        splitView={false}
        compareMethod={DiffMethod.LINES}
        leftTitle={oldTitle}
        rightTitle={newTitle}
        useDarkTheme={false}
        styles={{
          variables: {
            light: {
              diffViewerBackground: '#ffffff',
              diffViewerColor: '#283f49',
              addedBackground: '#e8f7ee',
              addedColor: '#16724e',
              removedBackground: '#fff0f2',
              removedColor: '#a6384b',
              wordAddedBackground: '#ccebd9',
              wordRemovedBackground: '#f8d7df',
              addedGutterBackground: '#def1e6',
              removedGutterBackground: '#fbe5e9',
              gutterBackground: '#f3f7f8',
              gutterColor: '#667a83',
            },
          },
        }}
      />
    </div>
  )
}
