// Direzione visiva (§10 del progetto): solo tema chiaro, niente verde. Il colore compare solo dove qualcosa
// si muove o richiede un intervento, quindi `success` e' Ink.
export const palette = {
    ink: '#16212B',
    slate: '#526170',
    mist: '#EDF0F3',
    cobalt: '#1B5BC2',
    amber: '#8A5300',
    red: '#B0261C',
};

export const theme = {
    dark: false,
    colors: {
        background: '#FFFFFF',
        surface: '#FFFFFF',
        'on-background': palette.ink,
        'on-surface': palette.ink,
        primary: palette.cobalt,
        secondary: palette.slate,
        error: palette.red,
        warning: palette.amber,
        info: palette.cobalt,
        success: palette.ink,
        mist: palette.mist,
    },
};
