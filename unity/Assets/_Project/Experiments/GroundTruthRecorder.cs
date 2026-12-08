using System;
using System.IO;
using MavSwarm.Bridge;
using UnityEngine;

namespace MavSwarm.Experiments
{
    /// <summary>
    /// Writes where every <see cref="SearchPerson"/> is to runs/&lt;mission_id&gt;_truth.json (repo root,
    /// git-ignored) once the server accepts the mission, so a run can be scored against the server log.
    /// </summary>
    public sealed class GroundTruthRecorder : MonoBehaviour
    {
        private BridgeClient bridge;
        private string writtenFor;

        private void Update()
        {
            if (bridge == null) bridge = FindFirstObjectByType<BridgeClient>();
            if (bridge == null || string.IsNullOrEmpty(bridge.MissionId) || bridge.MissionId == writtenFor) return;
            writtenFor = bridge.MissionId;
            Write(writtenFor);
        }

        private static void Write(string missionId)
        {
            SearchPerson[] people = FindObjectsByType<SearchPerson>(FindObjectsInactive.Exclude, FindObjectsSortMode.None);
            Array.Sort(people, (a, b) => string.CompareOrdinal(a.Id, b.Id));
            var truth = new Truth { mission_id = missionId, people = new PersonEntry[people.Length] };
            for (int i = 0; i < people.Length; i++)
            {
                Vector3 p = people[i].transform.position;
                truth.people[i] = new PersonEntry
                {
                    id = people[i].Id,
                    position = new[] { p.x, p.y, p.z },
                    is_target = people[i].IsTarget,
                    appearance = people[i].Appearance
                };
            }

            string folder = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", "runs"));
            Directory.CreateDirectory(folder);
            string file = Path.Combine(folder, missionId + "_truth.json");
            File.WriteAllText(file, JsonUtility.ToJson(truth, true));
            Debug.Log($"Ground truth for {missionId}: {people.Length} people -> {file}");
        }

        [Serializable] private sealed class Truth { public string mission_id; public PersonEntry[] people; }
        [Serializable] private sealed class PersonEntry { public string id; public float[] position; public bool is_target; public string appearance; }
    }
}
