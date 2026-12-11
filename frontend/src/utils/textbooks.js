export const subjects = {
  maths: 'Maths',
  science: 'Science',
  social_science: 'Social Science',
  physics: 'Physics',
  chemistry: 'Chemistry',
  biology: 'Biology',
};

export const textbookStandards = [9, 10, 11, 12];
const standardKey = 'study-tutor-standard';

export function getStudyStandard() {
  const standard = Number(localStorage.getItem(standardKey));
  return textbookStandards.includes(standard) ? standard : undefined;
}

export function saveStudyStandard(value) {
  if (textbookStandards.includes(Number(value))) {
    localStorage.setItem(standardKey, value);
  } else {
    localStorage.removeItem(standardKey);
  }
}
