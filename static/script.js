document.addEventListener('DOMContentLoaded', function() {
    afficherMusiques();

    async function afficherMusiques() {
        const response = await fetch('/musiques');
        const musiques = await response.json();
        const listeMusiques = document.getElementById('listeMusiques');
        listeMusiques.innerHTML = '';

        musiques.forEach(musique => {
            const div = document.createElement('div');
            div.className = 'musique';
            div.innerHTML = `
                <h3>${musique.titre} - ${musique.artiste}</h3>
                <audio controls>
                    <source src="/uploads/${musique.fichier}" type="audio/mpeg">
                </audio>
                <button onclick="likeMusique(${musique.id})">❤️ Like</button>
                <div class="comments" id="comments-${musique.id}"></div>
                <form onsubmit="addComment(${musique.id}, event)">
                    <input type="text" placeholder="Ajouter un commentaire..." required>
                    <button type="submit">Envoyer</button>
                </form>
            `;
            listeMusiques.appendChild(div);
            afficherCommentaires(musique.id);
        });
    }

    async function afficherCommentaires(musiqueId) {
        const response = await fetch(`/musique/${musiqueId}/comments`);
        const comments = await response.json();
        const container = document.getElementById(`comments-${musiqueId}`);
        container.innerHTML = comments.map(c =>
            `<p><strong>${c.username}</strong>: ${c.texte} (${new Date(c.date).toLocaleString()})</p>`
        ).join('');
    }

    window.likeMusique = async function(musiqueId) {
        await fetch(`/like/${musiqueId}`, { method: 'POST' });
        alert('Like ajouté !');
    };

    window.addComment = async function(musiqueId, event) {
        event.preventDefault();
        const texte = event.target.querySelector('input').value;
        await fetch(`/comment/${musiqueId}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ texte: texte })
        });
        event.target.reset();
        afficherCommentaires(musiqueId);
    };
});
