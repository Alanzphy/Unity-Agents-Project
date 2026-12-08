using UnityEngine;

namespace MavSwarm.Experiments
{
    /// <summary>Person in the search scenario (docs/data-model.md). Ground truth only: never sent to Python.</summary>
    public sealed class SearchPerson : MonoBehaviour
    {
        [SerializeField] private string id = "person-1";
        [SerializeField] private bool isTarget;
        [SerializeField] private string appearance = "olive jacket";

        public string Id => id;
        public bool IsTarget => isTarget;
        public string Appearance => appearance;
    }
}
