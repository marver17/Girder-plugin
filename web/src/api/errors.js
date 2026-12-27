/** Cosa e' successo e cosa fare: il messaggio del server, se c'e'. */
export function errorText(error) {
    if (error.responseJSON?.message) return error.responseJSON.message;
    if (error.status) return `Girder could not complete the request (HTTP ${error.status}). Try again.`;
    return 'Could not reach Girder. Check the connection and try again.';
}
